# Tuya LIDAR Vacuum

Home Assistant integration for Tuya LIDAR robot vacuums.

## Highlights

- Local control through Tuya LAN data points
- Cloud-assisted map rendering
- Room cleaning service
- Battery, status, cleaning stats, consumables, switches, selects, buttons, and number entities
- Product-profile based support for compatible Tuya LIDAR firmware

## Compatibility

Tested reference device:

- Philips Dustin 7100 / XU7100
- Product ID: `gdp2ihyaiciy0f21`

Other Tuya LIDAR vacuums may work if they expose compatible data points and map formats. Untested devices may require a product-specific profile, especially for map rendering and room cleaning commands.

## Requirements

You need:

- Tuya Device ID
- Tuya Local Key
- Robot LAN IP address
- Tuya IoT Access ID and Access Secret for map features

After installation, restart Home Assistant and add the integration from Settings → Devices & services.

## License

Licensed under GNU Affero General Public License v3.0 (AGPL-3.0). Modified versions that are distributed or made available over a network must keep the same license and provide the corresponding source code.
