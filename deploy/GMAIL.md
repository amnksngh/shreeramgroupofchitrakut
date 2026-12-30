# Gmail delivery and account recovery

Bhoomi keeps users, recovery-token hashes, MFA settings, and all business data in the local SQLite database. Gmail only delivers recovery and invitation messages. Cloudflare continues forwarding public HTTPS traffic to this server.

## Enable email on this host

1. Choose the Gmail or Google Workspace mailbox that will send Bhoomi mail.
2. Enable Google 2-Step Verification and create an app password. Availability depends on the account's policies: https://support.google.com/accounts/answer/185833
3. Run from a private terminal:

   ```bash
   cd /home/amnksngh/Projects/bhoomi
   .venv/bin/python scripts/configure-gmail.py
   systemctl --user restart bhoomi-sandbox.service
   ```

The script prompts for the address and a hidden app password, verifies Gmail authentication without sending a message, then atomically updates `~/.config/bhoomi-sandbox/environment` with mode 0600. It does not print secrets. Do not paste the app password into chat, source code, or a command argument. The Gmail account password is not an app password.

Gmail settings are `smtp.gmail.com`, port `587`, STARTTLS, with the full email address as both `SMTP_USERNAME` and `SMTP_FROM`. The app supports implicit TLS with `SMTP_SSL=true` and port `465` as well. `.env.example` and both Compose configurations contain the corresponding environment fields. Restart the service after changes. In Docker use private environment configuration on the destination host.

After configuration, test **Forgot password** with an account you own and **Email invitation** with an intended test recipient. No real email was sent during automated verification. Delivery errors appear in service logs without tokens or credentials. Recovery requests return the same response for known and unknown addresses. A failed SMTP send removes its recovery token; invitation failures roll back the new account.

## User flows

- **Forgot password:** one-time email link expires after 30 minutes.
- **Account security** (shield beside your profile): change password; set up or disable an authenticator.
- **Team & access → Email invitation:** user chooses their own password through a 24-hour link. Pending invitations cannot sign in before acceptance.
- **Team & access → Manage access → Generate recovery link:** administrator re-enters their password and second factor if enabled. Share the resulting link privately after verifying identity. This works without SMTP; master accounts and higher-privileged accounts retain existing access restrictions.
- MFA setup uses a manual authenticator setup key and confirmation code, then displays ten single-use recovery codes. Save these before closing. Password recovery does not bypass MFA: use the authenticator or a saved recovery code. If both are lost, recovery requires an owner-controlled offline procedure; there is no web bypass.
- Password and MFA changes sign out all sessions. Access changes and custom-role edits also revoke affected sessions and outstanding reset/invitation links.

Tokens are random, stored hashed, time limited, and consumed transactionally. Links use a URL fragment so tokens do not enter HTTP URLs or access logs. Authenticator codes reject reuse; recovery codes are stored hashed. MFA secrets must remain recoverable for verification and are stored in the private local database. Protect the database and its backups with the same care as server credentials.

## Custom roles

Custom roles can be renamed and their permissions edited. Permission grants remain limited to the editor's permissions; reserve/release permissions cannot be added. Built-in roles are protected. A user cannot edit a role assigned to themselves or change roles assigned to users beyond their authority. Reassign every assigned user, including inactive users, before deleting a role. Changes are audited.
