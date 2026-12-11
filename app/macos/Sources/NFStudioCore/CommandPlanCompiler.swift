import Foundation

/// 把命令组合编译成 nf-agent-plan/1；只生成计划，不执行。
public enum CommandPlanCompiler {
    public static func compile(routes: [String]) -> [String: Any] {
        let clean = routes.filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }.prefix(20)
        var steps: [[String: Any]] = []
        for (index, route) in clean.enumerated() {
            steps.append([
                "id": "s\(index)",
                "tool": "ui.navigate",
                "args": ["route": route],
                "effect": "read",
                "risk": "R0",
                "reversible": true
            ])
        }
        if steps.isEmpty {
            steps = [["id": "s0", "tool": "ui.navigate", "args": ["route": "library.home"], "effect": "read", "risk": "R0", "reversible": true]]
        }
        return [
            "schema": "nf-agent-plan/1",
            "id": "ap_command-compose",
            "goal": "组合命令并预检",
            "mode": "co_pilot",
            "steps": steps,
            "budget": ["max_steps": steps.count, "max_tokens": 1000, "max_seconds": 60],
            "permissions": ["profile": "co_pilot", "scopes": ["project"]],
            "status": "planned"
        ]
    }
}
