# Private chat edition (public source)

Independent server-hosted Persian chat; administrator and user passwords are requested separately during installation. The public Gritos application on main is unchanged.

## Online installation (Ubuntu, domain and HTTPS)

```bash
curl -fL https://raw.githubusercontent.com/smorad3363/gritos/private-chat/private-chat/install.sh -o install-private.sh
sudo bash install-private.sh YOUR_DOMAIN
```

This installer requires a clean server or a compatible installation. Existing custom deployments must be migrated with a backup.

## Privacy and data

Normal users can message the public room or the administrator privately. Only administrators see the online user list, and can retrieve retained text and media. The login page explicitly informs users that expiry and one-time viewing apply to ordinary users and the administrator retains content. Data on standard installations: `/var/lib/simple-chat/` (SQLite database and media). Password files are local only. Never commit runtime data, secrets, or certificates. Browser screenshot blocking is not guaranteed. Storage capacity is finite.

## Offline

The `offline/` directory contains the private installer and TLS launcher. The portable Python runtime, extras, and packaged app are required separately; these source files alone are not a complete offline ZIP.
