import { ExpressionResult } from "../types";

/**
 * Upper bound on compiled expression closures kept per engine.
 *
 * A page re-evaluates the same few hundred expressions on every render, but a
 * list-heavy page can touch thousands of distinct key expressions. 1024 entries
 * covers the hot set while keeping the retained memory bounded.
 */
const COMPILED_EXPRESSION_CACHE_LIMIT = 1024;

/** A normalized expression turned into a reusable evaluator closure. */
type CompiledExpression = (context: Record<string, any>) => any;

export class ExpressionEngine {
  private enableEvaluation: boolean;
  // Parsing an expression is a pure function of its text, so the parsed shape
  // is compiled once and reused. Previously every evaluation re-parsed the
  // string and walked it character by character (1.28µs × hundreds of bindings
  // per render). Insertion order doubles as the LRU order: a hit is re-inserted
  // at the tail, an overflow evicts the head.
  private compiledCache = new Map<string, CompiledExpression>();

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
      const compiled = this.getCompiledExpression(normalizedExpression);
      const resultValue = compiled(context);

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

  private getCompiledExpression(expression: string): CompiledExpression {
    const cached = this.compiledCache.get(expression);
    if (cached) {
      // Refresh LRU position.
      this.compiledCache.delete(expression);
      this.compiledCache.set(expression, cached);
      return cached;
    }
    const compiled = this.compile(expression);
    this.compiledCache.set(expression, compiled);
    if (this.compiledCache.size > COMPILED_EXPRESSION_CACHE_LIMIT) {
      const oldest = this.compiledCache.keys().next();
      if (!oldest.done) {
        this.compiledCache.delete(oldest.value);
      }
    }
    return compiled;
  }

  /**
   * Turn one normalized expression into a closure.
   *
   * Literals and plain paths become direct lookups; compound expressions
   * (`a and b`, `x == y`, `not p`) compile their operands recursively, so a
   * repeated evaluation never re-scans the string.
   */
  private compile(expression: string): CompiledExpression {
    const normalizedExpr = this.stripOuterParentheses(expression.trim());
    const orParts = this.splitLogicalExpression(normalizedExpr, "or");
    if (orParts.length > 1) {
      const operands = orParts.map((part) => this.compile(part));
      return (context) => operands.some((operand) => Boolean(operand(context)));
    }
    const andParts = this.splitLogicalExpression(normalizedExpr, "and");
    if (andParts.length > 1) {
      const operands = andParts.map((part) => this.compile(part));
      return (context) => operands.every((operand) => Boolean(operand(context)));
    }
    if (/^not\b/.test(normalizedExpr)) {
      const operand = this.compile(normalizedExpr.replace(/^not\b/, "").trim());
      return (context) => !Boolean(operand(context));
    }
    const equalityParts = this.splitComparisonExpression(normalizedExpr, "==");
    if (equalityParts) {
      const left = this.compile(equalityParts.left);
      const right = this.compile(equalityParts.right);
      return (context) => left(context) === right(context);
    }
    const inequalityParts = this.splitComparisonExpression(normalizedExpr, "!=");
    if (inequalityParts) {
      const left = this.compile(inequalityParts.left);
      const right = this.compile(inequalityParts.right);
      return (context) => left(context) !== right(context);
    }

    // Handle boolean and null
    if (normalizedExpr === "true" || normalizedExpr === "True") return () => true;
    if (normalizedExpr === "false" || normalizedExpr === "False") return () => false;
    if (normalizedExpr === "null" || normalizedExpr === "None") return () => null;
    if (normalizedExpr === "undefined") return () => undefined;

    // Handle strings
    if (
      (normalizedExpr.startsWith("'") && normalizedExpr.endsWith("'")) ||
      (normalizedExpr.startsWith('"') && normalizedExpr.endsWith('"'))
    ) {
      const literal = normalizedExpr.slice(1, -1);
      return () => literal;
    }

    // Handle numbers
    if (!isNaN(Number(normalizedExpr))) {
      const literal = Number(normalizedExpr);
      return () => literal;
    }

    const parts = this.normalizePathExpression(normalizedExpr).split(".");
    return (context) => {
      let current: any = context;
      for (const part of parts) {
        if (current === null || current === undefined) {
          return null; // Safe short-circuit
        }
        current = current[part];
      }
      return current;
    };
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
