# Private chat edition (public source)

Independent server-hosted Persian chat; administrator and user passwords are requested separately during installation. The public Gritos application on main is unchanged.

## Online installation (Ubuntu, domain and HTTPS)

```bash
curl -fL https://raw.githubusercontent.com/smorad3363/gritos/private-chat/private-chat/install.sh -o install-private.sh
sudo bash install-private.sh
```

This installer requires a clean server or a compatible installation. Existing custom deployments must be migrated with a backup.

## Admission and accounts

- Guests use a room code and their name, remembered in the same browser.
- Members register independently with name, mobile number and a personal password of at least eight characters. Returning members use their number and personal password, without a room code. Passwords are salted and hashed.
- The administrator assigns a room when approving a member. Guests require room-specific approval for each new visit after their sessions end; a remembered guest name is reused. Rejection revokes access, and kicking requires a new admission request.
- Mobile numbers are self-reported and visible only in the administrator's requests panel. No SMS verification service is configured; the administrator should verify a number independently before approving it.
- On upgrade, ordinary existing sessions are invalidated once, and users request approval on their next login. The administrator's existing login remains valid.

## Rooms and administration

- The original room and its password continue to work after upgrading.
- Administrators can create randomly named rooms with independent passwords, switch between rooms, rotate passwords, close or reopen rooms, and delete additional rooms.
- Users enter only the room matching their password. Names persist in the same browser and room until the user is kicked.
- Kicking revokes all current sessions of that user in the selected room and hides their previous conversations from both sides. The user can rejoin with their name and room password; this is not a permanent ban.
- One check marks a server-accepted message; two checks indicate that the intended recipient (or at least one other room participant for public messages) has seen it. Dots mark unread chats without sound.
- Users may delete their own messages for everyone; administrators may delete any room message. Ordinary deletion retains the administrative archive. A separate confirmed action deletes active database records and media files. Kicking offers the same retention choice, but retained kicked-user conversations are hidden from chat and exports; retained files are accessible only in the administrator's room file manager.
- Existing backups and already downloaded copies are not erased by active-data deletion.

## Data

Standard installations use `/var/lib/simple-chat/`. Offline installations use `/opt/private-chat-local/data/`. Keep the database, media and local key files together when backing up. Never commit runtime data, secrets, or certificates. Users are informed about administrator retention; storage capacity is finite. Browser screenshot blocking is not guaranteed.

## Offline

Extract `private-chat/offline/private-offline-linux-amd64.zip` and run `sudo bash install.sh LOCAL_IP`. The online and offline installers use the same source payload. The offline installation includes its local runtime and a TLS launcher.

## Tests

```bash
python3 private-chat/test_api.py
node --check private-chat/app.js
```

The API test uses an isolated temporary database and synthetic messages.
