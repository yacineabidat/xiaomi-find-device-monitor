# Xiaomi Find Device monitor

This repository checks **your own authenticated Xiaomi Cloud account** from a GitHub-hosted runner and alerts you through Telegram when Xiaomi Find Device obtains a location. The default device is `Redmi Note 14`.

It does not ask for your Xiaomi password, use an undocumented Xiaomi API, bypass CAPTCHA or 2FA, defeat a device lock, or run continuously. Each GitHub Actions invocation performs one normal web check through Playwright and exits. The schedule starts a new invocation approximately every five minutes, so your PC can be completely turned off.

> GitHub scheduled workflows are best-effort. A `*/5 * * * *` schedule can be delayed during busy periods and is not guaranteed real-time. Scheduled workflows run from the repository's default branch. In a public repository, GitHub automatically disables scheduled workflows after 60 days without repository activity, so re-enable it if monitoring is still needed then.

## Architecture

```text
GitHub schedule or manual Run workflow
  -> hosted Ubuntu runner
  -> restore minimal non-sensitive state cache
  -> decode encrypted XIAOMI_SESSION_B64 to a temporary 0600 file
  -> open Xiaomi Cloud with Playwright/Chromium
  -> open Find Device, select the configured device, click Locate once
  -> classify LOGIN_REQUIRED / NOT_LOCATED / LOCATED / UNKNOWN
  -> send Telegram alert only when the alert rules require it
  -> cache status + counter + SHA-256 fingerprint only
  -> delete the session and screenshot; runner is destroyed
```

The cache never contains an address, coordinates, screenshot, cookie, token, or Xiaomi session. Every cache key is unique to a workflow run, while the stable restore prefix recovers the most recently created prior state. Workflow concurrency is limited to one run so two checks cannot race each other.

## Alert behavior

| State | Meaning | Notification behavior |
|---|---|---|
| `NOT_LOCATED` | Xiaomi says it could not locate the phone | Normal success; no repetitive alert |
| `LOCATED` | A strong success phrase or semantic location marker is present | Alert on the transition into `LOCATED`; attach a private Telegram screenshot when possible |
| `LOGIN_REQUIRED` | Xiaomi redirected to sign-in or verification | One session-expired alert; no attempt to bypass the challenge |
| `UNKNOWN` | Timeout, changed UI, or ambiguous page | After three consecutive runs by default, send one diagnostic alert |

`ALERT_ON_CHANGED_LOCATION` defaults to `false`, which is the safest way to prevent repeated alerts while Xiaomi remains in `LOCATED`. A later `NOT_LOCATED -> LOCATED` transition alerts again. You can enable hashed-result comparison with an Actions variable if you specifically want another alert when the success-related page context changes.

## Files

```text
.github/workflows/xiaomi-monitor.yml  Scheduled and manual GitHub workflow
monitor.py                            One browser check, alerts, and state rules
xiaomi_classifier.py                 Pure, offline state classification
create_xiaomi_session.py             Local visible-browser session helper
decode_session.py                    Safe Base64 decoder used by Actions
tests/test_classifier.py             Tests that never contact Xiaomi
requirements.txt                     Playwright dependency
.gitignore                            Blocks sessions, screenshots, and state
```

## 1. Local setup on Windows with PowerShell

### Install Python

Install a current 64-bit Python 3 release from [python.org](https://www.python.org/downloads/windows/). During installation, enable **Add Python to PATH** if that option appears.

Open PowerShell in this repository folder and verify Python:

```powershell
py --version
```

Create and activate a virtual environment:

```powershell
py -m venv env
.\env\Scripts\Activate.ps1
```

If PowerShell blocks activation for this window, use:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\env\Scripts\Activate.ps1
```

Install the dependency and Chromium:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Run the offline tests:

```powershell
python -m unittest discover -s tests -v
```

## 2. Create your Xiaomi browser session locally

Run:

```powershell
python create_xiaomi_session.py
```

A Chromium window opens. In that window, manually:

1. Sign in to your own Xiaomi account.
2. Complete Xiaomi 2FA, CAPTCHA, verification, or any security prompt yourself.
3. Open **Find Device**.
4. Select **Redmi Note 14**, or your configured device.
5. Return to PowerShell and press Enter.

The script writes `xiaomi_state.json`. It contains authenticated cookies/session data. It does **not** contain your typed password, but it must still be treated like a password.

Confirm the repository's ignore file contains the Xiaomi session rule:

```powershell
Get-Content .gitignore | Select-String "xiaomi_state"
```

Never paste the session into an issue, commit, Actions log, chat, or email. You will verify Git's actual ignore behavior immediately after `git init` below.

## 3. Copy the session as Base64 without printing it

This command reads the session, converts it to Base64, and sends the result directly to the Windows clipboard:

```powershell
[Convert]::ToBase64String(
    [IO.File]::ReadAllBytes((Resolve-Path "xiaomi_state.json"))
) | Set-Clipboard
```

Do not run a command that prints the Base64 session into the terminal. Paste the clipboard only into the GitHub encrypted secret named `XIAOMI_SESSION_B64`.

GitHub repository secrets have a 48 KB limit. A normal Xiaomi-only Playwright state is usually small; if GitHub rejects the value as too large, do not commit it as a workaround. Recreate the state in a fresh browser context and ask for help with a secure alternative if it still exceeds the limit.

## 4. Create a Telegram bot and find the chat ID

1. Open Telegram and start a chat with the verified **@BotFather** account.
2. Send `/newbot`.
3. Follow its prompts for a bot name and username.
4. Copy the bot token privately. Anyone with this token can control the bot.
5. Open your new bot's chat, press **Start**, and send it a short message such as `hello`.

To obtain the chat ID without putting the token literally into PowerShell history:

```powershell
$BotToken = Read-Host "Paste the Telegram bot token"
$Updates = Invoke-RestMethod -Method Get -Uri "https://api.telegram.org/bot$BotToken/getUpdates"
$Updates.result | ConvertTo-Json -Depth 10
Remove-Variable BotToken
```

In the output, find the newest `message`, then its `chat`, then `id`. That number is `TELEGRAM_CHAT_ID`. If `result` is empty, send the bot another message and run the command again.

Keep both the token and chat ID private. The monitor never prints them.

## 5. Put the repository on GitHub

Create an empty GitHub repository. A public repository works because the sensitive values are GitHub Actions secrets and the cache is deliberately non-sensitive; a private repository provides additional privacy if your free Actions allowance is sufficient.

From PowerShell in this folder:

```powershell
git init
git check-ignore -v xiaomi_state.json
git add .
git status
git commit -m "Add Xiaomi Find Device monitor"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```

`git check-ignore` should show the matching `.gitignore` rule. Before committing, `git status` must **not** list `xiaomi_state.json`, `monitor_state.json`, or a PNG file.

## 6. Add GitHub Actions secrets

In the GitHub repository, open:

**Settings -> Secrets and variables -> Actions -> Secrets -> New repository secret**

Create these required secrets:

| Secret | Value |
|---|---|
| `XIAOMI_SESSION_B64` | Paste the Base64 clipboard value from step 3 |
| `TELEGRAM_BOT_TOKEN` | Token supplied by BotFather |
| `TELEGRAM_CHAT_ID` | Numeric chat ID from `getUpdates` |

Optional:

| Secret | Value |
|---|---|
| `DEVICE_NAME` | Exact Xiaomi UI device name; default is `Redmi Note 14` |

The device name is not normally sensitive, so you may instead create it under **Variables** as `DEVICE_NAME`. A secret takes precedence over a variable.

Never put secret values in workflow YAML. GitHub does not pass repository secrets to workflows triggered from untrusted forks.

## 7. First manual test

1. Open the repository's **Actions** tab.
2. Select **Xiaomi Monitor**.
3. Select **Run workflow**.
4. Leave **Send a monitor-working Telegram message** enabled.
5. Start the run and watch its step names.

The run should:

- install Chromium;
- pass the offline classifier tests;
- reconstruct the session without printing it;
- open Xiaomi Find Device and perform one check;
- print only a coarse state such as `Monitor result: NOT_LOCATED` and whether a locate action was clicked;
- send `Xiaomi monitor is working - Redmi Note 14 monitoring active.` after a conclusive check;
- save only `monitor_state.json` in the Actions cache;
- delete the temporary session and screenshot.

If the current state is `LOGIN_REQUIRED` or `UNKNOWN`, the workflow deliberately does not send the working message because it did not complete a conclusive check. It sends the applicable warning instead.

After the test, your computer may be completely powered off. GitHub-hosted runners perform later checks.

## 8. Optional email fallback

Email is optional. Add all of these GitHub secrets only if you want it:

- `SMTP_HOST`
- `SMTP_PORT`
- `SMTP_USERNAME`
- `SMTP_PASSWORD`
- `ALERT_EMAIL`

Create the Actions variable `SMTP_USE_SSL=true` for implicit TLS, commonly port 465. Leave it `false` for STARTTLS, commonly port 587. Your provider may require an app password. Missing email settings never block Telegram.

Email receives the alert text but not the potentially sensitive screenshot. Screenshots go directly to your private Telegram chat and are then deleted.

## Configuration

Create repository **Actions variables** for these optional settings:

| Variable | Default | Purpose |
|---|---:|---|
| `XIAOMI_URL` | `https://i.mi.com/` | Xiaomi Cloud URL; HTTPS is required |
| `DEVICE_NAME` | `Redmi Note 14` | Exact displayed device name |
| `CLICK_LOCATE` | `true` | Click one visible locate action per run |
| `SCREENSHOT_ALERTS` | `true` | Send a private screenshot with relevant alerts |
| `PAGE_TIMEOUT_MS` | `45000` | Navigation/selector timeout |
| `LOCATE_RESULT_TIMEOUT_MS` | `30000` | Maximum post-click result wait |
| `JITTER_MAX_SECONDS` | `8` | Random pre-click delay; set `0` to disable |
| `UNKNOWN_ALERT_THRESHOLD` | `3` | Consecutive ambiguous runs before warning |
| `ALERT_ON_CHANGED_LOCATION` | `false` | Alert on a changed success-context fingerprint while still located |

Phrase lists use `||` between entries. For example:

```text
Locate again||Relocate||Find Location||Localiser à nouveau
```

Available phrase variables are:

- `NOT_LOCATED_PHRASES`
- `SUCCESS_PHRASES`
- `LOGIN_PHRASES`
- `LOCATE_BUTTON_PHRASES`
- `FIND_DEVICE_PHRASES`

If a phrase variable is absent or blank, the English/French defaults in `xiaomi_classifier.py` are used. Alert text can be changed with `FOUND_MESSAGE`, `SESSION_MESSAGE`, `UNKNOWN_MESSAGE`, and `WORKING_MESSAGE` Actions variables.

## Session expiration

When Xiaomi redirects to login or verification, the monitor sends one message:

> ⚠️ Xiaomi session expired. Regenerate xiaomi_state.json and update XIAOMI_SESSION_B64.

Do not try to automate the challenge. On your Windows PC:

```powershell
.\env\Scripts\Activate.ps1
python create_xiaomi_session.py
[Convert]::ToBase64String(
    [IO.File]::ReadAllBytes((Resolve-Path "xiaomi_state.json"))
) | Set-Clipboard
```

Return to GitHub **Settings -> Secrets and variables -> Actions**, edit only `XIAOMI_SESSION_B64`, paste the new value, save it, and manually run the workflow again. No code change is needed.

## Diagnose selectors or a changed Xiaomi UI

`UNKNOWN` does not mean the phone was found. It means the page was ambiguous, timed out, or changed. The third consecutive `UNKNOWN` sends the attention message and, when possible, a temporary screenshot directly to Telegram. The workflow never publishes the screenshot as an artifact.

Check the Actions log for only these safe clues:

- `Xiaomi page timed out`
- `Browser check failed safely`
- `Monitor result: UNKNOWN`
- `Locate action clicked: no`

Do not enable Playwright protocol debug logging in a public run; it can expose URLs or page details.

To refine wording, add the exact visible label through the matching phrase variable or edit the defaults near the top of `xiaomi_classifier.py`. To refine map evidence, edit `detect_map_result_evidence()` in `monitor.py`. Selectors intentionally use roles, visible text, and semantic attributes instead of Xiaomi-generated class names.

If you ask someone for selector help, provide only:

1. a tightly cropped screenshot with the address, coordinates, account name, and device identifiers redacted; and
2. the small `outerHTML` snippet for the locate button or status element only.

Never provide the complete authenticated HTML, cookies, Local Storage, request headers, `xiaomi_state.json`, or its Base64 value.

## Stop immediately after recovery

After the phone is recovered:

1. Open **Actions -> Xiaomi Monitor**.
2. Use the workflow menu and choose **Disable workflow**.
3. Delete the `XIAOMI_SESSION_B64` repository secret.
4. Delete the local `xiaomi_state.json` when you no longer need it.
5. Optionally revoke the Telegram bot token through BotFather if the bot has no other purpose.

## Security boundaries

- Use this only for your own Xiaomi account and device.
- Manually complete all password, CAPTCHA, 2FA, and account-verification steps.
- Do not use this project to bypass Xiaomi protections, FRP, device locks, or rate limits.
- One workflow run makes at most one locate request.
- No location, address, coordinate, screenshot, or session is written to GitHub logs, repository files, artifacts, or the state cache.
- Telegram and SMTP errors are intentionally generic so tokens and authorization details cannot appear in logs.
