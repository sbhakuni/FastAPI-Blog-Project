# Simple Social

A full-stack social media app where users sign up, log in, share photos and videos with captions, and browse a shared feed. The backend is an async REST API built with FastAPI. The frontend is a Streamlit app. Media is stored on ImageKit's CDN, and users and posts are stored in SQLite.

## What this project demonstrates

| Skill | Where to look |
|---|---|
| Async REST API design | [app/app.py](app/app.py) |
| Authentication and authorization (JWT, per-user ownership checks) | [app/users.py](app/users.py), `delete_post` in [app/app.py](app/app.py) |
| Async database access with SQLAlchemy 2.0 and SQLite | [app/db.py](app/db.py) |
| Third-party service integration (ImageKit upload and delete) | [app/images.py](app/images.py), `/upload` and `/posts/{id}` |
| Pagination without extra count queries | `/feed` in [app/app.py](app/app.py) |
| Defensive error handling across API and UI | `api()` and `error_detail()` in [frontend.py](frontend.py) |
| Separate frontend and backend communicating over HTTP | [frontend.py](frontend.py) |

## Features

- **Accounts:** registration and login using `fastapi-users` with JWT bearer tokens (1 hour lifetime).
- **Upload:** share images (PNG, JPG) and videos (MP4, MOV, AVI, MKV, WebM) with a caption.
- **Feed:** newest-first feed with "Load more" pagination (10 posts per page).
- **Delete:** only the owner can delete a post. Deleting also removes the file from ImageKit.
- **Media display:** image captions are rendered as text overlays by ImageKit URL transformations. Videos are resized and padded to a uniform size.
- **Clear error messages:** unreachable backend, timeouts, bad credentials, duplicate emails, weak passwords, and expired sessions each show a specific message. An expired token returns the user to the login screen.

## Architecture

```mermaid
flowchart LR
    U[Browser] --> S[Streamlit frontend<br/>frontend.py]
    S -- HTTP + JWT --> A[FastAPI backend<br/>app/app.py]
    A --> D[(SQLite<br/>users, posts)]
    A -- upload / delete --> I[ImageKit CDN]
    S -- loads media by URL --> I
```

## Tech stack

- **Backend:** Python 3.11+, FastAPI, Uvicorn, SQLAlchemy (async), aiosqlite, fastapi-users
- **Frontend:** Streamlit, Requests
- **Storage:** SQLite for data, ImageKit for media
- **Tooling:** `uv` for dependency management

## API overview

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/register` | No | Create an account |
| POST | `/auth/jwt/login` | No | Get a JWT access token |
| GET | `/users/me` | Yes | Current user |
| POST | `/upload` | Yes | Upload media with a caption and create a post |
| GET | `/feed?limit=&offset=` | Yes | Paginated feed (`limit` 1-50) with `has_more` and `next_offset` |
| DELETE | `/posts/{post_id}` | Yes, owner only | Delete a post and its ImageKit file |

Interactive API docs are available at `http://localhost:8000/docs` while the backend is running.

## Design decisions

- **Pagination:** `/feed` fetches `limit + 1` rows to learn whether another page exists without a separate `COUNT` query. Ordering by `created_at` then `id` keeps pages stable when posts share a timestamp.
- **Ownership checks:** the server decides `is_owner` and enforces it on delete. The UI is never trusted.
- **Upload validation:** the server rejects unsupported content types (415) and files over 50 MB (413), streaming the file in chunks so oversized uploads are stopped early. The blocking ImageKit call runs in a worker thread so it does not stall other requests.
- **Failure handling on upload:** if ImageKit does not return 200, the API responds with 502 and no database row is created. Temporary files are always removed.
- **Delete order:** the ImageKit file is deleted first, so a failed delete does not leave an orphaned file. A file that is already missing (404) is treated as deleted.
- **Secrets:** all keys come from environment variables loaded from `.env`.

## Getting started

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- A free [ImageKit](https://imagekit.io) account

### Setup

```bash
git clone <repo-url>
cd "FastAPI Blog Project"
uv sync
cp .env.example .env   # then fill in the values
```

`.env` values:

| Variable | Description |
|---|---|
| `SECRET` | Long random string used to sign JWTs and tokens |
| `IMAGEKIT_PUBLIC_KEY` | From the ImageKit dashboard |
| `IMAGEKIT_PRIVATE_KEY` | From the ImageKit dashboard |
| `IMAGEKIT_URL` | Your ImageKit URL endpoint |

### Run

Use two terminals.

```bash
# Terminal 1: backend on http://localhost:8000
uv run python main.py
```

```bash
# Terminal 2: frontend on http://localhost:8501
uv run streamlit run frontend.py
```

The database tables are created automatically on first start.

## Project structure

```
.
├── main.py          # Uvicorn entry point
├── frontend.py      # Streamlit UI (login, feed, upload)
└── app/
    ├── app.py       # FastAPI app and routes
    ├── db.py        # SQLAlchemy models and async session
    ├── users.py     # fastapi-users setup and JWT strategy
    ├── schema.py    # Pydantic schemas
    └── images.py    # ImageKit client
```

## Known limitations and roadmap

- No automated tests yet.
- SQLite is used for simplicity. Switching to PostgreSQL only needs a different `DATABASE_URL` and a migration tool such as Alembic.
- Planned: edit captions, likes and comments, Docker setup, CI.
