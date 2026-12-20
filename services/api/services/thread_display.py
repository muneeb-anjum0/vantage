from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Comment

from services.shared.brief_text import display_text

_TEXT_FIELDS = {'body', 'claim', 'excerpt', 'heading', 'lead', 'message', 'note', 'prose', 'summary', 'text', 'title'}


def clean_saved_payload(payload, field=None):
    if isinstance(payload, list):
        return [clean_saved_payload(item, field) for item in payload]
    if isinstance(payload, dict):
        row = {key: clean_saved_payload(value, key) for key, value in payload.items()}
        if row.get('url'):
            for key in ('source', 'source_name'):
                if isinstance(row.get(key), str):
                    row[key] = display_text(row[key])
                    if not row[key] or row[key].casefold() == str(row.get('title', '')).casefold():
                        try:
                            hostname = urlsplit(row['url']).hostname
                        except (ValueError, AttributeError, TypeError):
                            hostname = None
                        row[key] = hostname or 'Unknown publisher'
        return row
    if not isinstance(payload, str):
        return payload
    if field == 'html':
        html = BeautifulSoup(payload, 'html.parser')
        for node in html.find_all(string=True):
            if isinstance(node, Comment):
                node.extract()
                continue
            cleaned = display_text(str(node))
            if cleaned and node[:1].isspace():
                cleaned = ' ' + cleaned
            if cleaned and node[-1:].isspace():
                cleaned += ' '
            node.replace_with(cleaned)
        return str(html)
    return display_text(payload) if field in _TEXT_FIELDS or field == 'bullets' else payload


def clean_saved_message(message):
    if message['role'] != 'assistant':
        return message
    return {**message, 'content': display_text(message['content']),
            'payload': clean_saved_payload(message.get('payload'))}
