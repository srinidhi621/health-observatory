# Health Observatory Daily

These sources are for a private deployment. The public copy uses reserved example.invalid hostnames. Replace the matching hostnames consistently in your own private build. Keep secrets, deployment settings, generated keys and bundles outside Git. The synthetic benchmark and OAuth preflight must use separate data stores.

## Data paths

- The local backup script packages SQLite, raw files and the optional exercise dictionary. It encrypts the archive on the Mac. The transfer client expects a separate vault service and compares downloaded chunks against the original. This directory does not include the vault server or a recovery key.
- The import script reads a verified restore, builds the Worker with a temporary verification key, and sends signed packets to the Daily service. It checks each returned entry. Signing authenticates the import. Daily stores readable summaries and compressed history in D1, separately from the encrypted vault.
- When a cron trigger, the Garmin secret and the verified enable flag are all configured, the Worker requests one stream per minute from 23:00 through 23:09 India time, for today and yesterday. It stores the Garmin responses in D1. The laptop can be offline.
- ChatGPT or Dot can use an approved OAuth connection to request a day, historical observations, an entire stored stream or sync status. A requested workout note stays pending in D1. These scripts do not copy notes back to the Mac. The test tools use separate flagged rows.

## Source layout

The build uses dependencies from ../cloud-preflight. The import script generates dist/key.mjs locally. Never commit it or use a live import to test a build. The Worker expects DB and OAUTH_KV bindings. See schema.sql for the Daily tables. The local verification script expects a built Worker and uses an isolated local runtime. No deployment or scheduled job is created by cloning this repository.
