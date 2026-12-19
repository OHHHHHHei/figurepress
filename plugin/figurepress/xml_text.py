"""Text and namespace-preserving XML utilities for native document editing."""

import re
from xml.etree import ElementTree as ET
from xml.parsers import expat


INVALID_XML_CHARS = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def normalize_newlines(text):
    return text.replace('\r\n', '\n').replace('\r', '\n')


def parse_xml(data):
    # Keep the original qualified names and xmlns declarations, including prefixes on user metadata.
    tree = ET.TreeBuilder(insert_comments=True, insert_pis=True)
    parser = expat.ParserCreate()
    parser.StartElementHandler = tree.start
    parser.EndElementHandler = tree.end
    parser.CharacterDataHandler = tree.data
    parser.CommentHandler = tree.comment
    parser.ProcessingInstructionHandler = tree.pi
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise ValueError(f'invalid XML: {exc}') from exc
    return tree.close()


def tag(node):
    return node.tag.rsplit(':', 1)[-1] if isinstance(node.tag, str) else ''


def child(node, *path):
    for name in path:
        if node is None:
            break
        node = next((element for element in node if tag(element) == name), None)
    return node
