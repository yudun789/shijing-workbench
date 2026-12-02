"""Supplied formula text stays native text at the project role size."""
from html import escape

def html(formula):
    return '<div style="height:100%;display:flex;align-items:center;justify-content:center;text-align:center;font-family:Course,\'Cambria Math\',sans-serif;color:#153e7a;font-size:'+str(formula['font_size'])+'px;line-height:1.3;font-weight:550;white-space:pre-wrap">'+escape('\n'.join(formula.get('lines',[formula['text']])))+'</div>'
