<!-- LOVABLE:BEGIN -->
> [!IMPORTANT]
> This project is connected to [Lovable](https://lovable.dev). Avoid rewriting
> published git history — force pushing, or rebasing/amending/squashing commits
> that are already pushed — as it rewrites history on Lovable's side and the
> user will likely lose their project history.
>
> Commits you push to the connected branch sync back to Lovable and show up in
> the editor, so keep the branch in a working state.
<!-- LOVABLE:END -->

## SchoolBot Mail (public/schoolbot-mail.py)

- The desktop app must stay dependency-free (Python standard library only) so PyInstaller can bundle it into a single double-clickable program.
- Mail content must never leave the user's computer: classification and drafting run against a local model (Ollama). Never route mail text through a cloud API by default — that would make each school use an invisible sub-processor under GDPR.
- Microsoft 365 mailboxes are reached with the device-code OAuth flow (app registration, no stored password) and Microsoft Graph; IMAP/SMTP with a password stays only as a manual fallback.
- The single Microsoft client id is a one-time Educlan setup step kept in `MS_CLIENT_ID`; never invent or hardcode a third party's client id.
- Desktop regression tests live in `tests/` and validate the JavaScript extracted from the evaluated Python PAGE string, because Python escape decoding can break otherwise valid embedded scripts.
- Windows executables are signed in the GitHub build via Azure Artifact Signing, and only when the AZURE_* repository secrets exist; without them the build stays unsigned so releases never break.
- Donation reminders use a separate local support state file and count process starts after binding the app port; this preserves mailbox settings and avoids counting page refreshes. Open the fixed donation page in the system browser so the desktop webview never handles payments or sends mailbox data.
- Outbound links from the desktop app (donation page, SchoolBot.be) are fixed constants opened through a dedicated endpoint in the system browser; never let the webview navigate to an external page, so mailbox data and the local session can never leak with it.

## SchoolBot Relais ProEco

- Build the ProEco import/export relay as a separate desktop program with its own entry point and icon, never as a SchoolBot Mail tab; it must not access mailboxes or reuse their credentials, so schools can install it without Microsoft authorization.
- The relay must stay dependency-free (Python standard library only) like SchoolBot Mail; its only data sources are the file the user drops into it and the school's own ProEco database.
- ProEco 4 stores its data in Firebird `.FDB` databases; reach them through ctypes on the `fbclient.dll` ProEco already installed, with Infodidac's official external accounts (`IDD<licence>L` read, `IDD<licence>E` write, charset NONE, dialect 3), never by parsing files or bundling a driver, so the relay stays a supported, dependency-free client.
- Open ProEco only with the read account inside a read-only transaction, and never store its password; writing into ProEco needs an explicit decision from Pascal first, because the write account bypasses every ProEco access right.
