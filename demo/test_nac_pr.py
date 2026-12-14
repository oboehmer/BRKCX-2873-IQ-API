import nac_pr


def asset(serial, level):
    return {"serial": serial, "model": "C9300", "criticality": {"importance": level}}


def facts(name, frozen=False, team="Campus Core"):
    return {
        "name": name,
        "site": "fra",
        "team": team,
        "service": "svc",
        "window": "Sat 02:00-04:00 UTC",
        "reviewer": "me",
        "frozen": frozen,
    }


AFFECTED = [asset("A", "CRITICAL"), asset("B", "CRITICAL"), asset("C", "HIGH"), asset("D", "HIGH"), asset("E", "LOW")]
CMDB = {"A": facts("sw-1"), "B": facts("sw-2", frozen=True), "C": facts("sw-3", team="Data Center"), "E": facts("sw-5")}


def test_split_keeps_importance_order():
    plan = nac_pr.build_plan(AFFECTED, CMDB, None, wave_size=2)
    assert [d.serial for d in plan.wave] == ["A", "C"]
    assert [d.serial for d in plan.later] == ["E"]
    assert [d.serial for d in plan.frozen] == ["B"]
    assert [d.serial for d in plan.unknown] == ["D"]


def test_labels_and_reviewers():
    plan = nac_pr.build_plan(AFFECTED, CMDB, None, wave_size=2)
    assert nac_pr.owner_labels(plan) == ["owner:campus-core", "owner:data-center"]
    assert nac_pr.reviewers(plan) == ["me"]


def test_write_then_rerun_skips_done(tmp_path):
    plan = nac_pr.build_plan(AFFECTED, CMDB, tmp_path, wave_size=2)
    nac_pr.write_files(plan, tmp_path)
    assert "server: false" in (tmp_path / "data/devices/sw-1.nac.yaml").read_text()
    again = nac_pr.build_plan(AFFECTED, CMDB, tmp_path, wave_size=2)
    assert [d.serial for d in again.done] == ["A", "C"]
    assert [d.serial for d in again.wave] == ["E"]


def test_body_lists_every_group():
    body = nac_pr.pr_body(nac_pr.build_plan(AFFECTED, CMDB, None, wave_size=2), total=5)
    for text in ("sw-1", "Held back: change freeze", "Not in the CMDB", "Later waves", "Not expressible"):
        assert text in body


def test_remediation_drives_yaml_title_and_done_check(tmp_path):
    from dataclasses import replace

    from remediations import DEFAULT, apply_config

    other = replace(
        DEFAULT,
        id="cdp-tlv",
        action="Disable the CDP application TLV",
        advisory_group="Catalyst 4500 CDP",
        config={"cdp": {"tlv": {"app": False}}},
    )
    text = apply_config(None, "sw-1", other.config)
    assert "cdp:\n          tlv:\n            app: false" in text
    plan = nac_pr.build_plan(AFFECTED, CMDB, tmp_path, wave_size=2, rem=other)
    assert nac_pr.pr_title(plan, other).startswith("Disable the CDP application TLV on 2 devices")
    nac_pr.write_files(plan, tmp_path, other)
    # files written for one remediation do not count as done for another
    assert not nac_pr.already_done(tmp_path, "sw-1", DEFAULT)
    assert nac_pr.already_done(tmp_path, "sw-1", other)


def test_existing_device_file_gets_only_the_added_lines(tmp_path):
    from remediations import DEFAULT, apply_config

    base = (
        "---\n# kept\niosxe:\n  devices:\n    - name: sw-1\n      configuration:\n"
        "        system:\n          hostname: sw-1\n"
    )
    merged = apply_config(base, "sw-1", DEFAULT.config)
    assert merged.startswith(base)  # comment, order and indentation untouched
    assert merged[len(base) :] == "          http:\n            server: false\n            secure_server: false\n"
    assert apply_config(merged, "sw-1", DEFAULT.config) == merged  # idempotent


def test_pr_state_never_duplicates():
    assert nac_pr.pr_state("", False) == "opened"
    assert nac_pr.pr_state("https://github.com/o/r/pull/1", False) == "updated"
    assert nac_pr.pr_state("https://github.com/o/r/pull/1", True) == "unchanged"


def test_pr_body_has_a_back_out():
    body = nac_pr.pr_body(nac_pr.build_plan(AFFECTED, CMDB, None, wave_size=2), total=5)
    assert "**Back-out:** revert this pull request" in body
