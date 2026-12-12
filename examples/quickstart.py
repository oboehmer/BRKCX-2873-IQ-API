"""BRKCX-2873 demo: Cisco IQ API from Python without any HTTP code in the demo functions.

Run:  python examples/quickstart.py         (reads IQ_TOKEN / IQ_REGION from .env)
All calls are read-only GETs. Cisco IQ has no sandbox: they act on your account's real data.
"""

from iq_api import IQClient, IQError

ASSETS = "/api/asset/v1/physicalAssets"


def demo_first_page(iq: IQClient) -> None:
    print("\n--- A small page of physical assets (max=2) ---")
    for asset in iq.get(ASSETS, max=2)["items"]:
        print(f"  {asset['model']:<20} {asset['serial']:<14} {asset['status']:<18} {asset['hostname'] or '-'}")


def demo_select_and_count(iq: IQClient) -> None:
    print("\n--- Ask for less / ask for the total ---")
    for asset in iq.get(ASSETS, select=["model", "serial"], max=3)["items"]:
        print(f"  {asset}")
    latest = iq.count(ASSETS, filter='status == "LATEST_INSTALLED"')
    print(f"  total assets: {iq.count(ASSETS)}")
    print(f"  on latest installed software: {latest}")


def demo_pagination(iq: IQClient) -> None:
    print("\n--- Paging (follows the Link header for you) ---")
    for n, asset in enumerate(iq.paginate(ASSETS, max=5, limit=12), start=1):
        print(f"  {n:2}. {asset['model']:<20} {asset['serial']}")


def demo_error_handling(iq: IQClient) -> None:
    print("\n--- Errors are problem documents ---")
    try:
        iq.get(ASSETS, select="noSuchField")
    except IQError as err:
        print(f"  status={err.status} codes={err.codes} trace={err.trace_id}")


if __name__ == "__main__":
    try:
        with IQClient() as iq:
            print(f"Using {iq.base_url} (region {iq.region})")
            demo_first_page(iq)
            demo_select_and_count(iq)
            demo_pagination(iq)
            demo_error_handling(iq)
    except IQError as err:
        raise SystemExit(f"IQ API error: {err}") from err
