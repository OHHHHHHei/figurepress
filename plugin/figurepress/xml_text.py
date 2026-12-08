"""Text rules shared by scene validation and draw.io editing."""

import re


INVALID_XML_CHARS = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def normalize_newlines(text):
    return text.replace('\r\n', '\n').replace('\r', '\n')
