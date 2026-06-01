import asyncio
import sys
from bleak import BleakClient


async def _get_services_compat(client: BleakClient):
    get_services = getattr(client, "get_services", None)
    if callable(get_services):
        return await get_services()
    return client.services

async def main(addr: str) -> None:
    print(f"Connecting to {addr}...")
    try:
        async with BleakClient(addr) as client:
            print("connected:", client.is_connected)
            services = await _get_services_compat(client)
            for service in services:
                print(f"Service {service.uuid}")
                for ch in service.characteristics:
                    props = getattr(ch, 'properties', None)
                    print(f"  Char {ch.uuid} props={props}")
    except Exception as e:
        print("Error:", e)

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("Usage: python ble_inspect.py <address>")
        sys.exit(1)
    asyncio.run(main(sys.argv[1]))
