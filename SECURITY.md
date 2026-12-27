# Security

Talkback listens on your own machine, speaks text that other programs hand it, and sends that text to a
text-to-speech provider.

## Supported versions
The latest release on `main`. Windows 10 and 11; other platforms are not supported.

## Trust model
- The HTTP server binds `127.0.0.1` only and refuses any other bind address. So does the second one, for your other
  computers, which exists only while `tailscale_devices` is `true` in `settings.json` (it is `false` from the start).
- Tailscale carries the second server's port to your own devices: Talkback adds one plain-http entry with
  `tailscale serve` and takes away only that one, also when another program has the port on this PC at a start. After
  **Quit** the entry stays until the next start, so another program that takes the port meanwhile can be reached by the
  devices your tailnet allows. It is never open to the internet: Talkback never uses
  `tailscale funnel`.
- Only a device signed in to the same Tailscale account as this PC may enter the second server. Tailscale names the
  account and the address of each request and replaces a name the sender wrote itself. Another account, a device without
  an account (one that belongs to a tag) and an address Tailscale does not know get `403`. A program on this PC could
  write those headers itself, and could use the first server anyway.
- Such a device can have a reply or a waiting notice spoken, and fetch `send.py`. It cannot read or change a setting,
  switch speaking or Hold on or off, or choose the provider or voice for a reply: everything else answers `404`. A web
  page cannot post there: a request with an `Origin` is refused, and `/say` takes `application/json` only.
- A reply from another device travels inside Tailscale's encrypted network to this PC, then goes to the chosen voice like
  any other. The log says which device sent it, never the words.
- `devices.json`, beside `settings.json`, lists the devices that have sent something: each one's Tailscale ID, its short
  name, a day on which it was heard and whether you removed it. It stays on this PC and `GET /status` does not return it.
- A device you **Remove** on the tab **General** of the setup window gets `403` for everything from its next request on,
  until you **Allow** it. It is known by its Tailscale ID, so another name or address does not let it back in. A device
  that is taken out of Tailscale and added again gets a new ID, and counts as a new device.
- If `devices.json` cannot be read as a list of devices, Talkback no longer knows whom you removed. It then lets no other
  device in, switches **Tailscale devices** off, keeps the file as `devices.bad.json` and says so in the log. After you
  switch it on again, on the tab **General**, the list is empty: remove your removed devices again.
- Replies held with **Hold replies** stay in memory and are never written to a file. A restart, or switching speaking
  off, loses them. The log says how many are held, never the words or the agent's name. No voice provider gets a
  reply while it is held.
- Once nothing is held, the reply that is next goes to its voice provider while the one before it is spoken, no more than
  one ahead. After you let go of Hold, all that was held is sent in this way, not only what needs you. If something
  else comes to be next, or you hold again, its audio is thrown away: the provider then got a reply that you did not
  hear. The audio waits in the private temporary directory and is deleted after use, or when it is thrown away.
- Any program already running as you can ask Talkback to speak. We accept that, because such a program could make
  sound itself. A web page in your **browser** must not be able to, so a request has to look like it came from a
  program on your machine.
- The words being spoken go to the top source in your voice order that can speak; if it fails, to the next one. Phonon
  runs on your computer, so the words it speaks stay there, and a new install has it first. OpenRouter, Groq, Gemini,
  Cartesia and an endpoint you added receive the words they speak. For a folder with a custom voice, they go to that
  voice's source first. Each key goes only to its own provider.
- Phonon's model and its 30 voices (about 72 MB) are downloaded once from `huggingface.co`, over HTTPS, at pinned
  revisions, into `voice/` in the Talkback folder: by the installer, or before Phonon first speaks when files are
  missing. The model is checked against its SHA-256. No key and no reply text goes with those requests. Once the files
  are there, Phonon asks nothing of the network.
- When an agent waits for you, the words are `<folder name> is waiting for you.`, with the name from the tab **Agents**.
  `send.py --waiting` sends Talkback nothing else the agent's hook says, such as the command or question it is asking about.
- `send.py` writes one file, `.talkback.json` (a random id and the folder's name), in the folder an agent runs in.
  `settings.json` keeps each agent's name and the last two parts of its folder path; `GET /status` does not return them.
  `talkback.log` has an agent's name only in the line for a reply dropped because its folder is switched off.
- When you open the voices of an OpenRouter model, or type one, the setup window reads OpenRouter's public model
  list, without a key. For a Cartesia model it reads Cartesia's voice list, with your Cartesia key, which goes only to
  Cartesia. **Test** in the window sends a fixed test line and that provider's key to that provider.
- After an update, Talkback and its setup window end an older copy of Talkback on its own port: only the one process
  listening on `127.0.0.1` there, after its `/status` answers like Talkback with a lower settings version.
- So that helper sessions are not spoken, `send.py` reads the `TALKBACK_QUIET` environment variable and checks whether
  a file named after the session id is in `%USERPROFILE%\.talkback\quiet`. It does not open that file.
- Keys stay in your own files or environment. They are never in this repository, the log, the settings that
  `GET /status` returns, or an error message.

## Guarantees the release must meet
These are verified before every release:

1. `/say` accepts `application/json` only, so a cross-origin page cannot post to it without a preflight, and
   requests carrying a foreign `Origin` are refused.
2. A request body is capped (100 KB) and the queue is bounded: 24 replies waiting and 200 held. What was held
   does not count towards the 24 once you let it go, so at most 224 wait. Excess is dropped and logged, never buffered
   forever.
3. Audio is written to a private temporary directory, not a predictable filename in `%TEMP%`.
4. `GET /status` reports settings with key paths and values redacted.
5. `settings.json` is written atomically; a corrupt file is kept as `settings.bad.json`, logged, and replaced with
   defaults instead of preventing startup.
6. `talkback.log` never contains reply text, not even inside a logged exception. A test proves it with a canary.
7. Every path put into a PowerShell command is quoted so it stays data, and the command is passed encoded.
8. Runtime dependencies are pinned, and `pip-audit` runs in CI.

Tests cover guarantees 1, 2, 4 and 5 (class `Hardening` in `tests/test_setup.py`; the 200 held in class `Bound` in
`tests/test_hold.py`) and the encoded auto-start call in 7 (class `StartedWith` in `tests/test_send.py`). In
`tests/test_security.py`, class `Guarantee3PrivateAudio` covers guarantee 3, class `F4ReplyTextInTheLog` guarantee 6
and class `F5CurlyQuoteInAPath` the quoting in 7. CI checks guarantee 8.

## Reporting a vulnerability
Open a private security advisory on the GitHub repository (Security → Report a vulnerability). Do not open a public
issue first. Include the version, what you did, and what happened; a reply usually comes within a few days.

If you think a key leaked, rotate it with the provider. Removing it from your machine is not enough on its own.

---
Made by Max Tiong ([github.com/mkraeborn](https://github.com/mkraeborn)) and Alts Agency
([alts.agency](https://alts.agency)).
