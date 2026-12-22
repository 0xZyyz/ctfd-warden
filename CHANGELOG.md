# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Honeypot flags: decoy flags (for any challenge or one challenge) that record every player who
  submits them, on a new Honeypots page, the team pages and the Teams ranking.
- A frontend in front of CTFd ([docs/frontend.md](docs/frontend.md)): with a frontend key, a site
  that calls CTFd for the players forwards each player's address, client headers and device id
  (`X-Warden-Client-*`), so client activity, shared devices, lockouts, flag sharing and honeypot
  hits are about the player and not the site. Without the key those headers are ignored.
- `POST /warden/frontend/event`: the frontend reports requests CTFd never sees (refused, or to its
  own pages); AI agents and automation among them are logged, against a player when the frontend
  knows whose request it is, else under *No account*.
- Downloads made with CTFd's signed file links (`?token=`, no session) are recorded against the
  player the link was made for: a link pasted into an AI assistant is fetched by the assistant.
- Client activity: attachment downloads, a User-Agent filter, and filters for attachments,
  browser automation marks and Playwright. The request history shows full addresses.

### Changed

- Behind a trusted frontend, *API token* means a player's token used without the frontend;
  calls the frontend makes for a browser are logged as *through the frontend*.

## [1.0.0] - 2026-10-30

First public release.

### Added

- Client activity: logging of self-identified AI agents, automation libraries, security tools,
  CTFd API tokens and in-page browser-automation marks, plus player token revocation.
- Shared devices: device-ID cookie and a list of devices used by several accounts or teams.
- Flag brute-force lockout per team (or user) and challenge, with configurable thresholds.
- Flag sharing: report the same unique flag (instancer or per-session regex flags) submitted by
  two accounts, live and by scanning past submissions.
- Fast solves: list players who solved several challenges in a short time, with configurable
  limits and ignored challenges.
- Team pages: one page per team (or player) with every signal Warden has about it, and a Teams
  tab that ranks teams by signals.
- Filters by player name, team name, challenge name and IP address on every admin page.
- Per-account challenge blocks with an admin UI.
- Optional team privacy filtering.
- `WARDEN_*` environment overrides for every feature switch.
- Install by cloning the repository into `CTFd/plugins/` (any folder name); works with any theme
  that renders `Plugins.scripts`, with no CTFd core or theme changes.

[Unreleased]: https://github.com/0xZyyz/ctfd-warden/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/0xZyyz/ctfd-warden/releases/tag/v1.0.0
