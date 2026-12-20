import re

from services.shared.article_text import clean_body

SOURCE_MARKER = re.compile(r'\bSource\s+S\d+\b|\[\s*S\d+(?:\s*[,;/]\s*S\d+)*\s*\]', re.I)
SLOP = re.compile(
    r'\b(?:this article discusses|the study explores|studies indicate|several studies show|'
    r'multiple sources report|research suggests that|it is important to note|in conclusion|'
    r'appears beneficial|can be a useful tool|varies in methodology|plays a crucial role|'
    r'ongoing debate exists|the first study|studies vary|some studies suggest|shows mixed results|'
    r'studies show|further research is needed)\b|\boverall,', re.I,
)


def display_text(value):
    value = clean_body(value.replace(chr(0x2014), ', ').replace(chr(0x2013), ' to '))
    value = re.sub(r'^\s*Source\s+S\d+\s+(?:indicates|states|reports|discusses|notes|shows)\s*(?:that\s+)?',
                   '', value, flags=re.I)
    value = re.sub(r'\b(?:according to|as reported by|as shown by)\s+(?=' + SOURCE_MARKER.pattern + r')',
                   '', value, flags=re.I)
    value = SOURCE_MARKER.sub('', value)
    value = re.sub(r'\s+([,.!?;:])', r'\1', value)
    return re.sub(r'\s{2,}', ' ', value).strip(' ,;:')
