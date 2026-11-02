from typing import List, Dict, Any
from ..contract.schema import ASTNode

class RecoveryLog:
    def __init__(self, node_id: str, issue: str, resolution: str):
        self.node_id = node_id
        self.issue = issue
        self.resolution = resolution

class NodeRecoveryEngine:
    def __init__(self, fallback_rules: List[Dict[str, Any]]):
        self.fallback_rules = fallback_rules
        self.recovery_logs = []
        
    def recover(self, ast_node: ASTNode) -> ASTNode:
        self._traverse_and_recover(ast_node)
        return ast_node
        
    def _traverse_and_recover(self, node: ASTNode):
        # Apply specific recovery rules
        
        if node.node_type == "component":
            # Rule 1: Missing component name fallback to generic box
            if not node.properties.get("componentName"):
                node.properties["componentName"] = "box"
                self.recovery_logs.append(
                    RecoveryLog(node.node_id, "Missing componentName", "Recovered to 'box'")
                )
                
            # Rule 2: Ensure ID exists if events are bound
            events = node.properties.get("events", {})
            if events and not node.properties.get("id"):
                generated_id = f"auto_id_{node.node_id}"
                node.properties["id"] = generated_id
                self.recovery_logs.append(
                    RecoveryLog(node.node_id, "Events bound without ID", f"Generated ID '{generated_id}'")
                )
                
        elif node.node_type == "control":
            # Rule 3: Loop expression normalization
            expr = node.properties.get("expression", "")
            if expr.startswith("{each:") and " as " not in expr:
                # Malformed loop like {each: list} -> {each: list as item}
                inner = expr[6:-1].strip()
                new_expr = f"{{each: {inner} as item}}"
                node.properties["expression"] = new_expr
                self.recovery_logs.append(
                    RecoveryLog(node.node_id, "Malformed each expression", f"Recovered to '{new_expr}'")
                )
                
        for child in node.children:
            self._traverse_and_recover(child)
            
    def get_recovery_logs(self) -> List[Dict[str, Any]]:
        return [{"node_id": log.node_id, "issue": log.issue, "resolution": log.resolution} for log in self.recovery_logs]
