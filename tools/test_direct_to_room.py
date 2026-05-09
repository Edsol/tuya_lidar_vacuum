import tinytuya

from tool_config import PROTO, require_local_device

DEVICE_ID, IP, LOCAL_KEY = require_local_device()
d = tinytuya.OutletDevice(DEVICE_ID, IP, LOCAL_KEY)
d.set_version(PROTO)
d.set_value(15, "qgAMUwEBAAEAAQAAAgAAAP8BCQ==")  # Stanza1

data = d.status()
print('Device status: %r' % data)
