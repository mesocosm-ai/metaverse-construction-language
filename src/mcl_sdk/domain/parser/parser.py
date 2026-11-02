import json
import re
from typing import List, Tuple, Dict, Any
from .lexer import Token
from ..contract.schema import ASTNode, LanguageType

class Parser:
    def __init__(self, language_type: LanguageType):
        self.language_type = language_type
        self.node_counter = 0
        
    def _create_node_id(self) -> str:
        self.node_counter += 1
        return f"node_{self.node_counter}"

    def _parse_attribute_block(self, source: str) -> Dict[str, Any]:
        """Parse a component attribute block with event-expression compatibility.

        Attribute blocks are JSON in the current contract, but MCL historically
        allowed event handlers to be written as bare expressions, for example
        ``"onClick": handle_edit_contact($contact.id)``.  Keep the relaxed
        behavior scoped to event values and never evaluate the expression here.
        """
        try:
            parsed = json.loads(source)
            if not isinstance(parsed, dict):
                raise json.JSONDecodeError("attribute block must be an object", source, 0)
            return parsed
        except json.JSONDecodeError as original_error:
            normalized = self._quote_unquoted_event_values(source)
            if normalized == source:
                raise original_error
            try:
                parsed = json.loads(normalized)
            except json.JSONDecodeError:
                raise original_error
            if not isinstance(parsed, dict):
                raise original_error
            return parsed

    def _quote_unquoted_event_values(self, source: str) -> str:
        """Quote bare ``on*`` handler names/calls without changing other values."""
        output: List[str] = []
        index = 0
        length = len(source)

        while index < length:
            char = source[index]
            if char not in "{,":
                output.append(char)
                index += 1
                continue

            output.append(char)
            index += 1
            key_start = index
            while index < length and source[index].isspace():
                index += 1
            if index >= length or source[index] != '"':
                index = key_start
                continue

            key_end = index + 1
            escaped = False
            while key_end < length:
                current = source[key_end]
                if current == '"' and not escaped:
                    break
                if current == "\\" and not escaped:
                    escaped = True
                else:
                    escaped = False
                key_end += 1
            if key_end >= length:
                index = key_start
                continue

            try:
                key = json.loads(source[index:key_end + 1])
            except json.JSONDecodeError:
                index = key_start
                continue
            output.append(source[key_start:index])
            output.append(source[index:key_end + 1])
            index = key_end + 1

            colon_start = index
            while index < length and source[index].isspace():
                index += 1
            if index >= length or source[index] != ":":
                index = colon_start
                continue
            output.append(source[colon_start:index + 1])
            index += 1

            value_start = index
            while index < length and source[index].isspace():
                index += 1
            if not isinstance(key, str) or not key.startswith("on") or index >= length or source[index] == '"':
                continue

            expression_start = index
            paren_depth = 0
            bracket_depth = 0
            brace_depth = 0
            quote: str | None = None
            escaped = False
            while index < length:
                current = source[index]
                if quote:
                    if current == quote and not escaped:
                        quote = None
                    escaped = current == "\\" and not escaped
                    index += 1
                    continue
                if current in "'\"":
                    quote = current
                elif current == "(":
                    paren_depth += 1
                elif current == ")" and paren_depth > 0:
                    paren_depth -= 1
                elif current == "[":
                    bracket_depth += 1
                elif current == "]" and bracket_depth > 0:
                    bracket_depth -= 1
                elif current == "{":
                    brace_depth += 1
                elif current == "}" and brace_depth > 0:
                    brace_depth -= 1
                elif current in ",}" and not any((paren_depth, bracket_depth, brace_depth)):
                    break
                index += 1

            raw_expression = source[expression_start:index].strip()
            if re.fullmatch(
                r"[A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)?(?:\s*\(.*\))?",
                raw_expression,
                flags=re.DOTALL,
            ):
                output.append(source[value_start:expression_start])
                output.append(json.dumps(raw_expression, ensure_ascii=False))
            else:
                output.append(source[value_start:index])

        return "".join(output)
        
    def parse(self, tokens: List[Token]) -> Tuple[ASTNode, List[str]]:
        root_node = ASTNode(
            node_id=self._create_node_id(),
            node_type=self.language_type.value,
        )
        diagnostics = []
        
        view_node = ASTNode(node_id=self._create_node_id(), node_type="view")
        style_node = ASTNode(node_id=self._create_node_id(), node_type="style")
        script_node = ASTNode(node_id=self._create_node_id(), node_type="script")
        
        if self.language_type == LanguageType.MCL:
            root_node.children.extend([view_node, style_node, script_node])
        else:
            root_node.children.append(script_node)
            
        current_section = script_node if self.language_type == LanguageType.MCS else None
        
        # Stacks for hierarchy based on indentation
        view_stack = [(view_node, -1)]
        current_selector_node = None
        last_view_node = None
        last_view_indent = -1
        
        script_lines = []
        
        for token in tokens:
            if token.token_type == "tag_open":
                if token.value == "view": current_section = view_node
                elif token.value == "style": current_section = style_node
                elif token.value == "script": current_section = script_node
                continue
            elif token.token_type == "tag_close":
                current_section = None
                continue
                
            if current_section == view_node:
                if token.token_type == "component":
                    while len(view_stack) > 1 and view_stack[-1][1] >= token.indent_level:
                        view_stack.pop()
                    parent = view_stack[-1][0]
                    match = re.match(r"^\[(.*?)\]", token.value)
                    comp_name = match.group(1) if match else "unknown"
                    new_node = ASTNode(
                        node_id=self._create_node_id(),
                        node_type="component",
                        source_range=token.source_range,
                        properties={"componentName": comp_name}
                    )
                    parent.children.append(new_node)
                    view_stack.append((new_node, token.indent_level))
                    last_view_node = new_node
                    last_view_indent = token.indent_level
                    
                elif token.token_type == "json_block":
                    try:
                        attrs = self._parse_attribute_block(token.value)
                        target = None
                        if last_view_node and last_view_indent == token.indent_level:
                            target = last_view_node
                        elif len(view_stack) > 1:
                            target = view_stack[-1][0]
                        if target:
                            for k, v in attrs.items():
                                if k == "id": target.properties["id"] = v
                                elif k == "class": target.properties["class"] = v
                                elif k.startswith("on"): 
                                    if "events" not in target.properties: target.properties["events"] = {}
                                    target.properties["events"][k] = v
                                else:
                                    if "attributes" not in target.properties: target.properties["attributes"] = {}
                                    target.properties["attributes"][k] = v
                    except json.JSONDecodeError as e:
                        diagnostics.append(f"JSON parsing error at line {token.source_range.start_line}: {str(e)}")
                        
                elif token.token_type == "control_block":
                    new_node = ASTNode(
                        node_id=self._create_node_id(),
                        node_type="control",
                        source_range=token.source_range,
                        properties={"expression": token.value}
                    )
                    while len(view_stack) > 1 and view_stack[-1][1] >= token.indent_level:
                        view_stack.pop()
                    parent = view_stack[-1][0]
                    parent.children.append(new_node)
                    view_stack.append((new_node, token.indent_level))
                    last_view_node = new_node
                    last_view_indent = token.indent_level
                    
                elif token.token_type == "text":
                    while len(view_stack) > 1 and view_stack[-1][1] >= token.indent_level:
                        view_stack.pop()
                    parent = view_stack[-1][0]
                    new_node = ASTNode(
                        node_id=self._create_node_id(),
                        node_type="text",
                        source_range=token.source_range,
                        properties={"text": token.value}
                    )
                    parent.children.append(new_node)
                    last_view_node = new_node
                    last_view_indent = token.indent_level
                    
            elif current_section == style_node:
                if token.token_type == "style_selector":
                    current_selector_node = ASTNode(
                        node_id=self._create_node_id(),
                        node_type="selector",
                        source_range=token.source_range,
                        properties={"selector": token.value}
                    )
                    style_node.children.append(current_selector_node)
                elif token.token_type == "style_prop" and current_selector_node:
                    if ":" in token.value:
                        k, v = token.value.split(":", 1)
                        if "properties" not in current_selector_node.properties:
                            current_selector_node.properties["properties"] = {}
                        current_selector_node.properties["properties"][k.strip()] = v.strip()
                        
            elif current_section == script_node:
                script_lines.append(token.value)
                
        if script_lines:
            script_node.properties["code"] = "\n".join(script_lines)
            
        from .rewriter import SemanticRewriterPipeline
        pipeline = SemanticRewriterPipeline()
        root_node = pipeline.process(root_node)
            
        return root_node, diagnostics
