"""Constants for the Velaflame integration."""

DOMAIN = "velaflame"
CLOUD_BASE = "https://h9537jo5mb.execute-api.us-east-1.amazonaws.com/dev/v1"
MDNS_TYPE = "_esp_local_ctrl._tcp.local."

CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_NODES = "nodes"          # {node_id: {"pop": str, "name": str}}
CONF_HOSTS = "hosts"          # {node_id: "ip[:port]"} manual overrides (options)
CONF_LOCAL_ONLY = "local_only"

DEVICE = "Velaflame"          # the RainMaker device name on every candle
P_NAME = "Name"
P_POWER = "Power"
P_HUE = "Hue"
P_SAT = "Saturation"
P_INTENSITY = "Intensity"
P_LIGHT_MODE = "Light Animation Mode"
P_WICK_MODE = "Wick Animation Mode"
P_HUE_SPLIT = "Hue Split"
P_SPEED = "Speed"
P_SCALE = "Scale"
P_FERMATA = "Fermata"

LOCAL_POLL = 10   # seconds
CLOUD_POLL = 30
