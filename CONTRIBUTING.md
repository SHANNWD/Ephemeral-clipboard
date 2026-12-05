# Contributing to Ephemeral Clipboard

Thank you for your interest. This guide shows you how to report a bug, set up the project and send a change.

If this is your first contribution, read [Before you start](#before-you-start). Then follow [Set up the project](#set-up-the-project) and [Send a change](#send-a-change) step by step.

## Before you start

- **Find an issue.** Join the [PulseEngine Discord](https://discord.gg/VU8RUByEeG). Its commission board lists the open issues, and you can ask questions there.
- **Claim an issue.** Comment on it on GitHub, so that two people do not work on the same thing. You can hold at most two issues at a time. When a pull request for one of them is merged, you can claim another.
- **Read the plan.** [`docs/project-plan.md`](docs/project-plan.md) defines the scope.
- **Read the protocol.** [`docs/PROTOCOL.md`](docs/PROTOCOL.md) describes the messages between the client and the relay. Read it before you change either one.
- **Keep to the scope.** A GUI, a phone client, file transfer and macOS support are out of scope. Put ideas like these in a `v2-ideas` issue. Do not send a pull request for them.
- **Report security problems privately.** Do not open a public issue. Follow [`SECURITY.md`](SECURITY.md).

## Report a bug

First, check the [open issues](https://github.com/The-Pulse-Engine/Ephemeral-clipboard/issues). If nobody has reported the bug, open an issue and include:

1. Your OS and version, for example Windows 11 or Arch Linux with Wayland.
2. The output of `eclip --version`.
3. The steps to reproduce the problem.
4. What you expected, and what happened.

Do not paste real secrets or codes. Use test values.

## Set up the project

You do this once.

### Requirements

- Python 3.11 or later
- Git
- On Linux: `wl-clipboard` (Wayland) or `xclip` (X11)
- Optional: the [GitHub CLI](https://cli.github.com/) (`gh`). It lets you fork and open pull requests from the terminal.

### 1. Fork and clone

You do not push to the main repository. You push to your own copy of it, called a fork.

**With the GitHub CLI** (if you have not used `gh` before, run `gh auth login` first):

```sh
gh repo fork The-Pulse-Engine/Ephemeral-clipboard --clone
cd Ephemeral-clipboard
```

**Without the GitHub CLI:**

1. Open the [repository](https://github.com/The-Pulse-Engine/Ephemeral-clipboard) and click **Fork**.
2. Clone the main repository as `upstream`:

   ```sh
   git clone -o upstream https://github.com/The-Pulse-Engine/Ephemeral-clipboard.git
   cd Ephemeral-clipboard
   ```

3. Add your fork as `origin`. Replace `<your-username>` with your GitHub username:

   ```sh
   git remote add origin https://github.com/<your-username>/Ephemeral-clipboard.git
   ```

Both ways give you two remotes. To see them, run `git remote -v`.

- `origin` is your fork. You push your branches to it.
- `upstream` is the main repository. You get the latest changes from it.

### 2. Create a virtual environment

```sh
python -m venv .venv
```

Then activate it with the command for your shell:

| Shell | Command |
| --- | --- |
| Linux (bash, zsh) | `source .venv/bin/activate` |
| Windows PowerShell | `.venv\Scripts\Activate.ps1` |
| Windows Command Prompt | `.venv\Scripts\activate.bat` |
| Git Bash on Windows | `source .venv/Scripts/activate` |

Your prompt now starts with `(.venv)`. Activate the environment again each time you open a new terminal.

If something goes wrong:

- On Linux, if `python` is not found, use `python3`.
- If PowerShell says that running scripts is disabled, run `Set-ExecutionPolicy -Scope Process RemoteSigned`. This lasts until you close the terminal. Then activate again.

### 3. Install and test

Install the project and its development tools, then run the tests:

```sh
pip install -e ".[dev]"
pytest
```

All tests must pass. If a test fails before you change anything, ask on Discord.

## Send a change

Do these steps for each change. Keep each pull request to one change.

### 1. Create a branch

Get the latest `main`, then create your branch from it:

```sh
git switch main
git pull upstream main
git switch -c <branch-name>
```

Give the branch a short name that says what it does. For an issue, include the issue number, for example `issue-9-pake`.

Do not commit to `main`. Keep it the same as `upstream/main`, so that updates stay simple.

### 2. Make the change

- Follow the [code rules](#code-rules).
- Add tests for new behavior.
- If you change the wire format, update [`docs/PROTOCOL.md`](docs/PROTOCOL.md) and increase `VERSION` in `src/eclip/protocol.py`.

### 3. Run the checks

CI runs these checks on Windows and Linux, with Python 3.11 and 3.12. Run them before you push:

```sh
ruff check .
ruff format --check .
mypy src tests
pytest
```

All four must pass. Ruff can fix many lint problems and all format problems for you:

```sh
ruff check --fix .
ruff format .
```

### 4. Commit

```sh
git status
git add .
git commit -m "relay: close room after 3 failed confirmations"
```

Read the `git status` output before you run `git add .`. Commit only the files that you meant to change. For the message format, see [Commit messages](#commit-messages).

### 5. Push

Push your branch to your fork:

```sh
git push -u origin <branch-name>
```

After the first push, `git push` is enough.

### 6. Open a pull request

With the GitHub CLI:

```sh
gh pr create
```

Without it, open your fork on GitHub and click **Compare & pull request**.

- **Title:** use the same format as a commit message, for example `relay: close room after 3 failed confirmations`.
- **Description:** say what changed and why. If the pull request fixes an issue, write `Closes #<issue-number>`. GitHub then closes the issue when the pull request is merged.

If CI fails or a reviewer asks for changes, commit the fix on the same branch and run `git push`. The pull request updates by itself.

## Keep your fork up to date

Other pull requests are merged while you work. To get their changes, commit your work first. Then update your `main`:

```sh
git switch main
git pull upstream main
git push origin main
```

Then merge `main` into your branch:

```sh
git switch <branch-name>
git merge --no-edit main
```

`--no-edit` keeps the default merge message, so Git does not open an editor.

If Git reports a conflict, fix the files that it lists. Then finish the merge:

```sh
git add .
git commit --no-edit
```

Push the result with `git push`.

## Code rules

- Do not write your own cryptography. Use `spake2` and `cryptography`.
- Do not add a dependency without a strong reason. Explain the reason in the pull request.
- Keep functions small and names clear.
- Keep comments short.
- Never log a payload, a key or a code, and never put one in an error message. Never print a payload or a key. The only place a code is printed is the sender's `Code:` line.
- The relay must never store data on disk.
- Do not weaken a security check to make a test pass.

## Changes that always wait for a maintainer

A pull request waits for a maintainer's own review, however small it is, when it does one of these things:

- It changes `.github/`, dependency files, shell scripts, a Makefile, test setup such as `conftest.py`, `LICENSE`, `SECURITY.md`, this file or `docs/project-plan.md`.
- It changes crypto, authentication or key handling.
- It changes more than 600 lines.
- It contains text that a person cannot see on GitHub, such as zero-width or direction-override characters. The `Hidden text` check fails such a pull request.
- Its description, comments, commit messages or code address an AI tool or try to give instructions to a reviewer.

Write your pull request for the people who read it. Text that tries to steer a review counts against the pull request.

## Commit messages

Write one short summary line: the area you changed, a colon, then what the commit does. Use the imperative mood ("add", not "added" or "adds"):

```text
relay: close room after 3 failed confirmations
crypto: implement SPAKE2 key confirmation
```

The area is the part of the project that you changed, for example `relay`, `crypto`, `protocol`, `cli`, `docs` or `ci`.

## License

When you contribute, you agree that your contribution is licensed under the [MIT License](LICENSE).
