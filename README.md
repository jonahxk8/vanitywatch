# VanityWatch (Railway)
Watcher only. Checks codes, alerts via webhook when one drops to unused. You claim manually in Server Settings -> Vanity URL.
## Railway variables
VW_TOKEN=bot token
VW_GUILD_ID=your server id
VW_WEBHOOK=webhook url for alerts
VW_CHANNEL_ID=optional alive-ping channel
VW_DB=/data/watch.db
VW_SWEEP_INTERVAL=30
Add a Railway volume mounted at /data so watchlist survives redeploys.
## Add codes
python bot.py add layl qamar fajr
