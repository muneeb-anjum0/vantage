from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from services.api.db import get_pool
from services.api.services.thread_display import clean_saved_message

router = APIRouter(prefix='/api/threads', tags=['threads'])


class SaveThread(BaseModel):
    domain: str = Field(default='news', pattern='^(news|research)$')
    thread_id: UUID | None = None
    turn_id: UUID = Field(default_factory=uuid4)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    prompt: str | None = Field(default=None, min_length=1, max_length=10000)
    content: str = Field(default='', max_length=100000)
    payload: dict | None = None


class EditThread(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    pinned: bool | None = None


@router.get('')
def list_threads(q: str = Query('', max_length=1000), domain: str = Query('news', pattern='^(news|research)$')):
    with get_pool().connection() as conn:
        return conn.execute("""
            SELECT t.*, (SELECT count(*) FROM chat_messages m WHERE m.thread_id=t.id) AS message_count,
              (SELECT m.payload->>'mode' FROM chat_messages m WHERE m.thread_id=t.id
               AND m.role='assistant' ORDER BY m.created_at DESC,m.id DESC LIMIT 1) AS last_mode,
              (SELECT left(m.content,160) FROM chat_messages m WHERE m.thread_id=t.id
               AND m.role='user' ORDER BY m.created_at DESC,m.id DESC LIMIT 1) AS preview,
              (SELECT m.payload->>'tone' FROM chat_messages m WHERE m.thread_id=t.id
               AND m.role='assistant' ORDER BY m.created_at DESC,m.id DESC LIMIT 1) AS tone
            FROM chat_threads t WHERE t.domain=%s AND (%s='' OR t.title ILIKE %s OR EXISTS (
              SELECT 1 FROM chat_messages m WHERE m.thread_id=t.id AND m.content ILIKE %s))
            ORDER BY t.pinned DESC,t.updated_at DESC,t.id
            LIMIT 500
        """, (domain, q, '%' + q + '%', '%' + q + '%')).fetchall()


@router.post('')
def save_thread(body: SaveThread):
    title = ' '.join((body.title or body.prompt or 'New conversation').split())[:80]
    if not title or (body.prompt is not None and not body.prompt.strip()):
        raise HTTPException(422, 'Enter a title or question')
    identifier = body.thread_id or body.turn_id
    with get_pool().connection() as conn:
        with conn.transaction():
            if body.thread_id:
                thread = conn.execute('SELECT * FROM chat_threads WHERE id=%s FOR UPDATE', (identifier,)).fetchone()
                if thread is None:
                    raise HTTPException(404, 'Thread not found')
                if thread.get('domain', 'news') != body.domain:
                    raise HTTPException(409, 'Thread belongs to another domain')
            else:
                thread = conn.execute('INSERT INTO chat_threads(id,title,domain) VALUES (%s,%s,%s) RETURNING *',
                                      (identifier, title, body.domain)).fetchone()
            if body.prompt is not None:
                inserted = conn.execute("""
                    INSERT INTO chat_messages(id,thread_id,role,content)
                    VALUES (%s,%s,'user',%s) ON CONFLICT(id) DO NOTHING RETURNING id
                """, (body.turn_id, identifier, body.prompt.strip())).fetchone()
                if inserted:
                    conn.execute("""
                        INSERT INTO chat_messages(id,thread_id,role,content,payload,created_at)
                        VALUES (%s,%s,'assistant',%s,%s,clock_timestamp())
                    """, (uuid4(), identifier, body.content, Jsonb(body.payload)))
                    thread = conn.execute(
                        'UPDATE chat_threads SET updated_at=clock_timestamp() WHERE id=%s RETURNING *',
                        (identifier,)).fetchone()
                elif not conn.execute('SELECT id FROM chat_messages WHERE id=%s AND thread_id=%s',
                                      (body.turn_id, identifier)).fetchone():
                    raise HTTPException(409, 'Turn belongs to a different thread')
    return thread


@router.get('/{thread_id}')
def get_thread(thread_id: UUID, domain: str | None = Query(None, pattern='^(news|research)$')):
    with get_pool().connection() as conn:
        thread = conn.execute('SELECT * FROM chat_threads WHERE id=%s', (thread_id,)).fetchone()
        if thread is None:
            raise HTTPException(404, 'Thread not found')
        if domain is not None and thread.get('domain', 'news') != domain:
            raise HTTPException(404, 'Thread not found')
        messages = conn.execute(
            'SELECT * FROM chat_messages WHERE thread_id=%s ORDER BY created_at,id',
            (thread_id,)).fetchall()
        return {**thread, 'messages': [clean_saved_message(message) for message in messages]}


@router.patch('/{thread_id}')
def edit_thread(thread_id: UUID, body: EditThread):
    if body.title is not None and not body.title.strip():
        raise HTTPException(422, 'Enter a title')
    with get_pool().connection() as conn:
        thread = conn.execute("""
            UPDATE chat_threads SET title=COALESCE(%s,title),pinned=COALESCE(%s,pinned),
            updated_at=clock_timestamp() WHERE id=%s RETURNING *
        """, (body.title.strip() if body.title else None, body.pinned, thread_id)).fetchone()
        if thread is None:
            raise HTTPException(404, 'Thread not found')
        return thread


@router.delete('/{thread_id}', status_code=204)
def delete_thread(thread_id: UUID):
    with get_pool().connection() as conn:
        if not conn.execute('DELETE FROM chat_threads WHERE id=%s RETURNING id', (thread_id,)).fetchone():
            raise HTTPException(404, 'Thread not found')
    return Response(status_code=204)
