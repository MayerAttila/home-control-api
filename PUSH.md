# Mobile notifications

Run one PWA worker. Install `requirements-push.txt` in the gateway's Python environment.
Enable `HC_PUSH_ENABLED=1` on that unit only. Keep the existing HTTPS, session, same-origin
and network restrictions. Allow outgoing HTTPS to the browser's push provider. No inbound
port is needed. The desktop API does not expose the mobile endpoint.

Keep the working directory private and persistent with umask 0077. Back up
`push-private.pem` and `push.sqlite3` securely. Neither belongs in a build, repository or log.
The database contains device delivery credentials and a session digest. After logout or
expiry the next poll drops the subscription. Sign in again and enable notifications to renew.
Replacing the private key requires clearing the old browser subscription.

The worker checks once a minute while devices are registered. It reads the configured
profile's alerts and flags from `HC_PUSH_PERSONAL` (default
`../household/jellyfin/personal`), without acknowledging alerts on behalf of the desktop.
The first successful sample establishes the download and personal baseline.
Household transfers come from the local Media service. Everyone with Downloads access
and the notification preference receives generic ready and failure alerts.
System warnings cover a missing or read-only mount (`HC_PUSH_MOUNT`, default
`/mnt/media`), free space below 10%, and temperatures of 85 °C or higher.
An offline host cannot send its own outage alert. Delivery is best effort. Short-lived
events between samples can be missed. Simultaneous events of one kind are grouped.

Use Settings → Notifications in the installed app to enable, test or disable delivery.
Tests use simulated delivery and do not send messages to real devices.
