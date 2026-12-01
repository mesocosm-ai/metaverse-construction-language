from typing import List, Dict, Any
from ..contract.schema import ASTNode

class Rewriter:
    def rewrite(self, root: ASTNode) -> ASTNode:
        raise NotImplementedError

class TextProjectionRewriter(Rewriter):
    def rewrite(self, root: ASTNode) -> ASTNode:
        self._traverse(root)
        return root
        
    def _traverse(self, node: ASTNode):
        if node.node_type == "component" or node.node_type == "container":
            attrs = node.properties.get("attributes", {})
            
            # Extract 'text' from direct properties or attributes
            text_val = None
            if "text" in node.properties:
                text_val = node.properties.pop("text")
            elif "text" in attrs:
                text_val = attrs.pop("text")
                
            if text_val is not None:
                node.properties["textContent"] = text_val
                
        for child in node.children:
            self._traverse(child)

from .registry import ComponentRegistry

class FallbackRewriter(Rewriter):
    def rewrite(self, root: ASTNode) -> ASTNode:
        self._traverse(root)
        return root
        
    def _traverse(self, node: ASTNode):
        if node.node_type == "component":
            comp_name = node.properties.get("componentName", "")
            node.properties.pop("renderRole", None)
            if ComponentRegistry.is_built_in(comp_name):
                node.properties["isBuiltIn"] = True
                schema = ComponentRegistry.get_schema(comp_name)
                attrs = node.properties.get("attributes", {})
                
                # Check required attributes
                fallback = False
                for req in schema["required"]:
                    if req not in attrs and req not in node.properties:
                        # For img, url or src
                        if comp_name == "img" and req == "url" and ("src" in attrs or "src" in node.properties):
                            continue
                        fallback = True
                        break
                        
                # Check events for button
                if comp_name == "button":
                    events = node.properties.get("events", {})
                    if "onClick" not in events:
                        # Wait, onClick might be in events or attributes
                        if "onClick" not in attrs:
                            # Not strictly a fallback that breaks rendering, but warning
                            pass
                            
                if fallback:
                    node.properties["fallback"] = True
            else:
                node.properties["isBuiltIn"] = False
                if self._has_valid_click_event(node.properties.get("events", {})):
                    node.properties["renderRole"] = "button"
                
        for child in node.children:
            self._traverse(child)

    @staticmethod
    def _has_valid_click_event(events: Dict[str, Any]) -> bool:
        for event_name, method_name in events.items():
            normalized_name = str(event_name or "").strip().lower()
            dom_event_name = normalized_name[2:] if normalized_name.startswith("on") else normalized_name
            if dom_event_name == "click" and str(method_name or "").strip():
                return True
        return False

class StyleResolver(Rewriter):
    def rewrite(self, root: ASTNode) -> ASTNode:
        # Find style node
        style_node = next((c for c in root.children if c.node_type == "style"), None)
        if not style_node:
            return root
            
        # Build content-only maps. Selector-based visual styles must stay in CSS text
        # instead of being lowered into node inline styles, otherwise class/id/:hover
        # rules lose to runtime inline style assignment.
        #
        # SVG content is a special case: ``content`` contains markup rather than a
        # CSS value, so it has to be copied onto the SVG component before the
        # browser renderer runs.  The old implementation only indexed id
        # selectors, which made perfectly valid class-based icon definitions
        # silently fall back to the default icon.
        svg_content_by_id = {}
        svg_content_by_class = {}
        svg_content_by_component = None
        
        for selector_node in style_node.children:
            selector = selector_node.properties.get("selector", "")
            props = selector_node.properties.get("properties", {})

            content = props.get("content")
            if not content:
                continue

            # Content selectors follow the same id/class selector forms as the
            # style compiler: JSON selectors are supported for compatibility,
            # as are the conventional #id and .class forms.
            selector = selector.strip()
            if selector.startswith("{"):
                import json
                try:
                    sel_dict = json.loads(selector)
                    if "id" in sel_dict:
                        svg_content_by_id[str(sel_dict["id"])] = content
                    elif "class" in sel_dict:
                        for class_name in str(sel_dict["class"]).split():
                            svg_content_by_class[class_name] = content
                except (TypeError, ValueError):
                    pass
            elif selector.startswith("#") and ":" not in selector:
                svg_content_by_id[selector[1:].strip()] = content
            elif selector.startswith(".") and ":" not in selector:
                svg_content_by_class[selector[1:].strip()] = content
            elif selector in {"[svg]", "svg"}:
                # A component selector is useful for a shared icon.  More
                # specific id/class content still wins when both are present.
                svg_content_by_component = content

        self._traverse_and_inject(
            root,
            svg_content_by_id,
            svg_content_by_class,
            svg_content_by_component,
        )
        return root
        
    def _traverse_and_inject(
        self,
        node: ASTNode,
        svg_content_by_id: Dict[str, str],
        svg_content_by_class: Dict[str, str],
        svg_content_by_component: str | None,
    ):
        if node.node_type == "component" or node.node_type == "container":
            attrs = node.properties.get("attributes", {})
            node_id = node.properties.get("id") or attrs.get("id")
            class_value = node.properties.get("class") or attrs.get("class")
            comp_name = node.properties.get("componentName")

            if comp_name == "svg":
                content = svg_content_by_id.get(str(node_id)) if node_id else None
                if content is None and class_value:
                    classes = str(class_value).split()
                    content = next(
                        (svg_content_by_class[class_name] for class_name in classes if class_name in svg_content_by_class),
                        None,
                    )
                if content is None:
                    content = svg_content_by_component
                if content is not None:
                    node.properties["svgContent"] = content
                    # FallbackRewriter runs before style resolution and marks an
                    # SVG without an id as fallback.  Class/component selectors
                    # are also valid content bindings, so a successfully
                    # resolved SVG must override that provisional fallback.
                    node.properties.pop("fallback", None)
                else:
                    node.properties["fallback"] = True
                 
        for child in node.children:
            self._traverse_and_inject(
                child,
                svg_content_by_id,
                svg_content_by_class,
                svg_content_by_component,
            )

class SemanticRewriterPipeline:
    def __init__(self):
        self.rewriters = [
            TextProjectionRewriter(),
            FallbackRewriter(),
            StyleResolver()
        ]
        
    def process(self, root: ASTNode) -> ASTNode:
        for rewriter in self.rewriters:
            root = rewriter.rewrite(root)
        return root
