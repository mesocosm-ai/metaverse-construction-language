import re
from typing import List
from mcl_sdk.model import BaseModel
from ..contract.schema import SourceRange

class Token(BaseModel):
    token_type: str  # 'tag_open', 'tag_close', 'component', 'control_block', 'style_selector', 'script_line', 'text', 'json_block'
    value: str
    source_range: SourceRange
    indent_level: int = 0

class SourceCursor:
    def __init__(self, source_code: str):
        self.source_code = source_code
        self.lines = source_code.split('\n')
    
    def get_snippet(self, source_range: SourceRange) -> str:
        if source_range.start_line == source_range.end_line:
            return self.lines[source_range.start_line - 1][source_range.start_col:source_range.end_col]
        # Multi-line snippet
        start = self.lines[source_range.start_line - 1][source_range.start_col:]
        end = self.lines[source_range.end_line - 1][:source_range.end_col]
        middle = self.lines[source_range.start_line:source_range.end_line - 1]
        return '\n'.join([start] + middle + [end])

class Lexer:
    def __init__(self, source_cursor: SourceCursor, language_type: str = "MCL"):
        self.cursor = source_cursor
        self.language_type = language_type
    
    def _get_indent_level(self, line: str) -> int:
        return len(line) - len(line.lstrip())

    def tokenize(self) -> List[Token]:
        tokens = []
        current_section = "script" if self.language_type == "MCS" else None
        
        in_json_block = False
        json_buffer = []
        json_start_line = 0
        json_start_col = 0
        json_indent = 0
        json_balance = 0
        
        for i, line in enumerate(self.cursor.lines):
            line_num = i + 1
            stripped = line.strip()
            indent = self._get_indent_level(line)
            
            if not stripped and not in_json_block:
                continue
                
            # Handle sections
            if stripped in ["<view>", "<style>", "<script>"]:
                current_section = stripped[1:-1]
                tokens.append(Token(
                    token_type="tag_open",
                    value=current_section,
                    source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(line)),
                    indent_level=indent
                ))
                continue
            elif stripped in ["</view>", "</style>", "</script>"]:
                current_section = None
                tokens.append(Token(
                    token_type="tag_close",
                    value=stripped[2:-1],
                    source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(line)),
                    indent_level=indent
                ))
                continue
                
            if not current_section:
                continue
                
            # Section specific lexing
            if current_section == "view":
                if in_json_block:
                    json_buffer.append(line)
                    json_balance += stripped.count("{") - stripped.count("}")
                    if json_balance <= 0:
                        in_json_block = False
                        full_json = "\n".join(json_buffer).strip()
                        if full_json.endswith(':'):
                            full_json = full_json[:-1].strip()
                        tokens.append(Token(
                            token_type="json_block",
                            value=full_json,
                            source_range=SourceRange(start_line=json_start_line, start_col=json_start_col, end_line=line_num, end_col=len(line)),
                            indent_level=json_indent
                        ))
                        json_buffer = []
                    continue
                
                if stripped == '{' or stripped.startswith('{') and not stripped.endswith('}'):
                    in_json_block = True
                    json_buffer.append(line)
                    json_start_line = line_num
                    json_start_col = indent
                    json_indent = indent
                    json_balance = stripped.count("{") - stripped.count("}")
                    continue
                    
                if stripped.startswith("{") and stripped.endswith("}"):
                    # Control block {when: ...} or {each: ...} or single line JSON
                    if "when:" in stripped or "each:" in stripped:
                        tokens.append(Token(
                            token_type="control_block",
                            value=stripped,
                            source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(line)),
                            indent_level=indent
                        ))
                    else:
                        # single line JSON block attached to previous component
                        tokens.append(Token(
                            token_type="json_block",
                            value=stripped,
                            source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(line)),
                            indent_level=indent
                        ))
                    continue
                    
                if stripped.startswith("[") and "]" in stripped:
                    # Component declaration
                    # Check if there is inline JSON
                    m = re.match(r"^(\[.*?\])(.*)", stripped)
                    if m:
                        comp_part = m.group(1).strip()
                        rest_part = m.group(2).strip()
                        
                        tokens.append(Token(
                            token_type="component",
                            value=comp_part,
                            source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(comp_part)),
                            indent_level=indent
                        ))
                        
                        if rest_part.startswith("{") and rest_part.endswith("}"):
                            tokens.append(Token(
                                token_type="json_block",
                                value=rest_part,
                                source_range=SourceRange(start_line=line_num, start_col=indent + len(comp_part), end_line=line_num, end_col=len(line)),
                                indent_level=indent
                            ))
                        elif rest_part.startswith("{"):
                            in_json_block = True
                            json_buffer.append(rest_part)
                            json_start_line = line_num
                            json_start_col = indent + len(comp_part)
                            json_indent = indent
                            json_balance = rest_part.count("{") - rest_part.count("}")
                else:
                    tokens.append(Token(
                        token_type="text",
                        value=stripped,
                        source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(line)),
                        indent_level=indent
                    ))
            elif current_section == "style":
                # MCL style selectors support component, JSON id/class, and
                # conventional #id/.class forms.  Treat the latter two as
                # selectors here so they reach StyleCompiler/StyleResolver
                # instead of being discarded as style properties.
                if (
                    stripped.startswith("[")
                    or stripped.startswith("{")
                    or stripped.startswith("#")
                    or stripped.startswith(".")
                ):
                    tokens.append(Token(
                        token_type="style_selector",
                        value=stripped,
                        source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(line)),
                        indent_level=indent
                    ))
                else:
                    tokens.append(Token(
                        token_type="style_prop",
                        value=stripped,
                        source_range=SourceRange(start_line=line_num, start_col=indent, end_line=line_num, end_col=len(line)),
                        indent_level=indent
                    ))
            elif current_section == "script":
                tokens.append(Token(
                    token_type="script_line",
                    value=line,  # Keep full line to preserve indent
                    source_range=SourceRange(start_line=line_num, start_col=0, end_line=line_num, end_col=len(line)),
                    indent_level=indent
                ))
                
        return tokens
