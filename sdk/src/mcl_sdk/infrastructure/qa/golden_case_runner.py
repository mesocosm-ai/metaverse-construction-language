import os
import json
from typing import Dict, Any, List
from ...application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from ...domain.contract.schema import LanguageType
from .diff_analyzer import DiffAnalyzer, DiffItem

class GoldenCaseRunner:
    def __init__(self, orchestrator: CompileOrchestrator, diff_analyzer: DiffAnalyzer):
        self.orchestrator = orchestrator
        self.diff_analyzer = diff_analyzer
        
    def run_suite(self, cases_dir: str, contract_version: str, profile_name: str) -> List[Dict[str, Any]]:
        results = []
        
        if not os.path.exists(cases_dir):
            return results
            
        for root, _, files in os.walk(cases_dir):
            for file in files:
                if file.endswith((".mcl", ".mcs")):
                    file_path = os.path.join(root, file)
                    lang_type = LanguageType.MCL if file.endswith(".mcl") else LanguageType.MCS
                    
                    with open(file_path, "r", encoding="utf-8") as f:
                        source_code = f.read()
                        
                    req = CompileRequest(
                        source_code=source_code,
                        language_type=lang_type,
                        contract_version=contract_version,
                        profile_name=profile_name,
                        target="default"
                    )
                    
                    actual_snapshot = self.orchestrator.compile(req)
                    
                    # Expected snapshot would be loaded from .expected.json
                    expected_path = file_path + ".expected.json"
                    diffs = []
                    
                    # Simulated verification against expected JSON if it exists
                    # For this implementation, we focus on the structure required by the blueprint
                    
                    results.append({
                        "file_path": file_path,
                        "actual": actual_snapshot,
                        "diffs": diffs
                    })
                    
        return results
