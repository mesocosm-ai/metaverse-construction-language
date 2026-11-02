import { ExpressionResult } from "../types";

export class ExpressionEngine {
  private enableEvaluation: boolean;

  constructor(enableEvaluation: boolean) {
    this.enableEvaluation = enableEvaluation;
  }

  public evaluate(expression: string, context: Record<string, any>): ExpressionResult {
    const normalizedExpression = this.normalizePathExpression(expression.trim());
    if (!this.enableEvaluation) {
      return {
        isSuccess: false,
        originalExpression: expression,
        normalizedExpression,
        resultValue: null,
        errorMessage: "Local expression evaluation is disabled",
      };
    }

    try {
      // Basic property accessor parser (no eval/new Function allowed per Part 17)
      const resultValue = this.safeEvaluate(normalizedExpression, context);

      return {
        isSuccess: true,
        originalExpression: expression,
        normalizedExpression,
        resultValue,
      };
    } catch (error: any) {
      return {
        isSuccess: false,
        originalExpression: expression,
        normalizedExpression,
        resultValue: null, // Safe short-circuit fallback
        errorMessage: error.message,
      };
    }
  }

  private safeEvaluate(expr: string, context: Record<string, any>): any {
    const normalizedExpr = this.stripOuterParentheses(expr.trim());
    const orParts = this.splitLogicalExpression(normalizedExpr, "or");
    if (orParts.length > 1) {
      return orParts.some((part) => Boolean(this.safeEvaluate(part, context)));
    }
    const andParts = this.splitLogicalExpression(normalizedExpr, "and");
    if (andParts.length > 1) {
      return andParts.every((part) => Boolean(this.safeEvaluate(part, context)));
    }
    if (/^not\b/.test(normalizedExpr)) {
      return !Boolean(this.safeEvaluate(normalizedExpr.replace(/^not\b/, "").trim(), context));
    }
    const equalityParts = this.splitComparisonExpression(normalizedExpr, "==");
    if (equalityParts) {
      return this.safeEvaluate(equalityParts.left, context) === this.safeEvaluate(equalityParts.right, context);
    }
    const inequalityParts = this.splitComparisonExpression(normalizedExpr, "!=");
    if (inequalityParts) {
      return this.safeEvaluate(inequalityParts.left, context) !== this.safeEvaluate(inequalityParts.right, context);
    }

    // Handle boolean and null
    if (normalizedExpr === "true" || normalizedExpr === "True") return true;
    if (normalizedExpr === "false" || normalizedExpr === "False") return false;
    if (normalizedExpr === "null" || normalizedExpr === "None") return null;
    if (normalizedExpr === "undefined") return undefined;

    // Handle strings
    if (
      (normalizedExpr.startsWith("'") && normalizedExpr.endsWith("'")) ||
      (normalizedExpr.startsWith('"') && normalizedExpr.endsWith('"'))
    ) {
      return normalizedExpr.slice(1, -1);
    }

    // Handle numbers
    if (!isNaN(Number(normalizedExpr))) {
      return Number(normalizedExpr);
    }

    const pathExpression = this.normalizePathExpression(normalizedExpr);
    const parts = pathExpression.split(".");
    let current = context;
    for (const part of parts) {
      if (current === null || current === undefined) {
        return null; // Safe short-circuit
      }
      current = current[part];
    }
    return current;
  }

  private normalizePathExpression(expr: string): string {
    if (expr.startsWith("$self.")) {
      return expr.substring(6);
    }
    if (expr.startsWith("self.")) {
      return expr.substring(5);
    }
    if (expr.startsWith("$")) {
      return expr.substring(1);
    }
    return expr;
  }

  private stripOuterParentheses(expr: string): string {
    let current = expr.trim();
    while (current.startsWith("(") && current.endsWith(")") && this.hasBalancedOuterParentheses(current)) {
      current = current.slice(1, -1).trim();
    }
    return current;
  }

  private hasBalancedOuterParentheses(expr: string): boolean {
    let depth = 0;
    let inString: string | null = null;
    for (let index = 0; index < expr.length; index += 1) {
      const char = expr[index];
      const previous = index > 0 ? expr[index - 1] : "";
      if ((char === "'" || char === '"') && previous !== "\\") {
        if (inString === char) {
          inString = null;
        } else if (!inString) {
          inString = char;
        }
        continue;
      }
      if (inString) {
        continue;
      }
      if (char === "(") {
        depth += 1;
      } else if (char === ")") {
        depth -= 1;
        if (depth === 0 && index < expr.length - 1) {
          return false;
        }
      }
      if (depth < 0) {
        return false;
      }
    }
    return depth === 0;
  }

  private splitLogicalExpression(expr: string, operator: "and" | "or"): string[] {
    const parts: string[] = [];
    let depth = 0;
    let inString: string | null = null;
    let startIndex = 0;
    const paddedExpr = ` ${expr} `;
    for (let index = 0; index < paddedExpr.length; index += 1) {
      const char = paddedExpr[index];
      const previous = index > 0 ? paddedExpr[index - 1] : "";
      if ((char === "'" || char === '"') && previous !== "\\") {
        if (inString === char) {
          inString = null;
        } else if (!inString) {
          inString = char;
        }
        continue;
      }
      if (inString) {
        continue;
      }
      if (char === "(") {
        depth += 1;
        continue;
      }
      if (char === ")") {
        depth = Math.max(depth - 1, 0);
        continue;
      }
      if (depth > 0) {
        continue;
      }
      const token = ` ${operator} `;
      if (paddedExpr.slice(index, index + token.length) === token) {
        const part = paddedExpr.slice(startIndex, index).trim();
        if (part) {
          parts.push(part);
        }
        startIndex = index + token.length;
        index += token.length - 1;
      }
    }
    const tail = paddedExpr.slice(startIndex).trim();
    if (tail) {
      parts.push(tail);
    }
    return parts.length > 0 ? parts : [expr];
  }

  private splitComparisonExpression(
    expr: string,
    operator: "==" | "!="
  ): { left: string; right: string } | null {
    let depth = 0;
    let inString: string | null = null;
    for (let index = 0; index < expr.length - 1; index += 1) {
      const char = expr[index];
      const previous = index > 0 ? expr[index - 1] : "";
      if ((char === "'" || char === '"') && previous !== "\\") {
        if (inString === char) {
          inString = null;
        } else if (!inString) {
          inString = char;
        }
        continue;
      }
      if (inString) {
        continue;
      }
      if (char === "(") {
        depth += 1;
        continue;
      }
      if (char === ")") {
        depth = Math.max(depth - 1, 0);
        continue;
      }
      if (depth > 0) {
        continue;
      }
      if (expr.slice(index, index + operator.length) === operator) {
        return {
          left: expr.slice(0, index).trim(),
          right: expr.slice(index + operator.length).trim(),
        };
      }
    }
    return null;
  }
}
