from typing import Optional
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Depends, Query
from fastapi.responses import JSONResponse
from app.schema import PostCreate, PostResponse, UserCreate, UserRead, UserUpdate
from app.db import Post, create_db_and_tables, get_async_session, User
from sqlalchemy.ext.asyncio import AsyncSession
from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlalchemy import select
from app.images import imagekit
from imagekitio.models.UploadFileRequestOptions import UploadFileRequestOptions
from imagekitio.exceptions.UnknownException import UnknownException
import asyncio
import os
import tempfile
from uuid import UUID
from app.users import auth_backend, current_active_user, fastapi_users

ALLOWED_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "video/mp4",
    "video/quicktime",
    "video/x-msvideo",
    "video/x-matroska",
    "video/webm",
}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_db_and_tables()
    yield

app = FastAPI(lifespan=lifespan) 

app.include_router(
    fastapi_users.get_auth_router(auth_backend),
    prefix="/auth/jwt",
    tags=["auth"],
)

app.include_router(
    fastapi_users.get_register_router(UserRead, UserCreate),
    prefix="/auth",
    tags=["auth"],
)

app.include_router(
    fastapi_users.get_verify_router(UserRead),
    prefix="/auth",
    tags=["auth"],
)

app.include_router(
    fastapi_users.get_users_router(UserRead, UserUpdate),
    prefix="/users",
    tags=["users"],
)

@app.post("/upload")
async def upload_file(
    file: UploadFile = File(...),
    caption: str = Form(""),
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session)
):
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported file type. Upload a PNG, JPG, MP4, MOV, AVI, MKV or WebM file.")

    temp_file_path = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix=os.path.splitext(file.filename)[1]
        ) as temp_file:
            temp_file_path = temp_file.name
            size = 0
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"File too large. The limit is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
                temp_file.write(chunk)

        def send_to_imagekit():
            with open(temp_file_path, "rb") as f:
                return imagekit.upload_file(
                    file=f,
                    file_name=file.filename,
                    options=UploadFileRequestOptions(
                        use_unique_file_name=True,
                        tags=["backend-upload"]
                    )
                )

        upload_result = await asyncio.to_thread(send_to_imagekit)

        if upload_result.response_metadata.http_status_code == 200:
                    
            post = Post(
                user_id=user.id,
                caption=caption,
                url=upload_result.url,
                file_type="video" if file.content_type.startswith("video/") else "image",
                file_name=upload_result.name,
                file_id=upload_result.file_id
            )

            session.add(post)
            await session.commit()
            await session.refresh(post)
            return post

        raise HTTPException(status_code=502, detail="Upload to ImageKit failed")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            os.unlink(temp_file_path)
        file.file.close()

@app.get("/feed")
async def get_feed(
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session)
):
    result = await session.execute(
        select(Post)
        .order_by(Post.created_at.desc(), Post.id.desc())  # id breaks ties for stable paging
        .offset(offset)
        .limit(limit + 1)  # one extra row signals another page exists
    )
    page = result.scalars().all()
    has_more = len(page) > limit
    page = page[:limit]

    # SQL join fails: posts.user_id and user.id are stored in different UUID formats in SQLite
    user_ids = {post.user_id for post in page}
    result = await session.execute(select(User).where(User.id.in_(user_ids)))
    emails = {u.id: u.email for u in result.scalars().all()}
    rows = [(post, emails.get(post.user_id, "Unknown")) for post in page]

    posts_data = [
        {
            "id": str(post.id),
            "user_id": str(post.user_id),
            "caption": post.caption,
            "url": post.url,
            "file_type": post.file_type,
            "file_name": post.file_name,
            "created_at": post.created_at.isoformat(),
            "is_owner": post.user_id == user.id,
            "email": email,
        }
        for post, email in rows
    ]

    return {"posts": posts_data, "has_more": has_more, "next_offset": offset + len(rows)}


@app.delete("/posts/{post_id}")
async def delete_post(post_id: str, session: AsyncSession = Depends(get_async_session), user: User = Depends(current_active_user),):
    try:
        try:
            post_uuid = UUID(post_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid post ID format")

        result = await session.execute(select(Post).where(Post.id == post_uuid))
        post = result.scalars().first()

        if not post:
            raise HTTPException(status_code=404, detail="Post not found")
        
        if post.user_id != user.id:
            raise HTTPException(status_code=403, detail="You don't have permission to delete this post")

        if post.file_id:
            try:
                await asyncio.to_thread(imagekit.delete_file, post.file_id)
            except UnknownException as e:
                # SDK has no 404 branch for delete, so a missing file surfaces as UnknownException
                if e.response_metadata.http_status_code != 404:
                    raise HTTPException(status_code=502, detail="Failed to delete media from ImageKit")
            except Exception:
                raise HTTPException(status_code=502, detail="Failed to delete media from ImageKit")

        await session.delete(post)
        await session.commit()

        return JSONResponse(content={"success": True, "message": "Post deleted successfully"})

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
# # In-memory store
# text_posts = {
#     1: {"title": "First post", "content": "Hello world"},
#     2: {"title": "Second post", "content": "FastAPI is nice"},
# }

# @app.get("/posts")
# def get_all_posts(limit: Optional[int] = None):
#     if limit:
#         return list(text_posts.values())[:limit]
#     return text_posts


# @app.get("/posts/{id}")
# def get_post(id: int):
#     if id not in text_posts:
#         raise HTTPException(status_code=404, detail="Post not found")
#     return text_posts.get(id)


# @app.post("/posts")
# def create_post(post: PostCreate) -> PostResponse:
#     new_id = max(text_posts.keys()) + 1 if text_posts else 1
#     new_post = {"title": post.title, "content": post.content}
#     text_posts[new_id] = new_post
#     return new_post