# web/

The web page. Start it from the repository root: `python3 web/app.py --port 8765`.

| File | What it does |
|---|---|
| `app.py` | The server (standard library only, 127.0.0.1) and the run manager that starts the agents |
| `index.html` | The one page |
| `users.py` | Sign-in, roles, project membership, viewers and delegation. `python3 web/users.py list` |
| `notify.py` | Approval emails. `python3 web/notify.py check` |
| `metrics.py` | Metrics and alerts computed from the run records |

`users.json`, `users-sessions.json` and `.operator-token` are generated and git-ignored.
