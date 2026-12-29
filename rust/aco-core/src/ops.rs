//! Vectorized Data Table operations & safe recursive-descent AST formula evaluator.
//! Mirrors `core/data_ops.py`: formula columns, dtype conversion, binning, standardize,
//! select_where, subset, sort, join, concat, split, transpose, and summary.

use std::collections::{HashMap, HashSet};
use std::sync::Arc;

use indexmap::IndexMap;

use crate::stats::{cmp_f64_total, mean_f64, quantile_sorted_linear, var_two_pass};
use crate::table::{
    build_categorical_column, disambiguate_name, format_compact_f64, Column, ColumnData,
    DataTable, ModelingType, ROW_EXCLUDED, ROW_HIDDEN, ROW_SELECTED,
};

// ── Safe AST Formula Lexer / Parser / Evaluator ──────────────────────────────

#[derive(Debug, Clone, PartialEq)]
enum Tok {
    Num(f64),
    Str(String),
    Ident(String),
    Plus,
    Minus,
    Star,
    StarStar,
    Slash,
    SlashSlash,
    Percent,
    EqEq,
    NotEq,
    Lt,
    LtEq,
    Gt,
    GtEq,
    LParen,
    RParen,
    Comma,
    And,
    Or,
    Not,
    Tilde,
    If,
    Else,
    Eof,
}

fn tokenize_formula(input: &str) -> Result<Vec<Tok>, String> {
    let chars: Vec<char> = input.chars().collect();
    let mut out = Vec::new();
    let mut i = 0usize;
    while i < chars.len() {
        let ch = chars[i];
        if ch.is_whitespace() {
            i += 1;
            continue;
        }
        if ch == '"' || ch == '\'' {
            let quote = ch;
            i += 1;
            let mut s = String::new();
            while i < chars.len() && chars[i] != quote {
                if chars[i] == '\\' && i + 1 < chars.len() {
                    i += 1;
                    let esc = match chars[i] {
                        'n' => '\n',
                        't' => '\t',
                        'r' => '\r',
                        other => other,
                    };
                    s.push(esc);
                } else {
                    s.push(chars[i]);
                }
                i += 1;
            }
            if i >= chars.len() {
                return Err("Unterminated string literal in formula.".to_string());
            }
            i += 1; // closing quote
            out.push(Tok::Str(s));
            continue;
        }
        if ch.is_ascii_digit() || (ch == '.' && i + 1 < chars.len() && chars[i + 1].is_ascii_digit())
        {
            let start = i;
            let mut seen_dot = false;
            while i < chars.len() {
                if chars[i].is_ascii_digit() {
                    i += 1;
                } else if chars[i] == '.' && !seen_dot {
                    seen_dot = true;
                    i += 1;
                } else {
                    break;
                }
            }
            if i < chars.len() && (chars[i] == 'e' || chars[i] == 'E') {
                let save = i;
                i += 1;
                if i < chars.len() && (chars[i] == '+' || chars[i] == '-') {
                    i += 1;
                }
                let exp_start = i;
                while i < chars.len() && chars[i].is_ascii_digit() {
                    i += 1;
                }
                if i == exp_start {
                    i = save;
                }
            }
            let num_s: String = chars[start..i].iter().collect();
            let v = num_s
                .parse::<f64>()
                .map_err(|_| format!("Invalid number '{num_s}' in formula."))?;
            out.push(Tok::Num(v));
            continue;
        }
        if ch.is_ascii_alphabetic() || ch == '_' {
            let start = i;
            i += 1;
            while i < chars.len() && (chars[i].is_ascii_alphanumeric() || chars[i] == '_') {
                i += 1;
            }
            let ident: String = chars[start..i].iter().collect();
            let tok = match ident.as_str() {
                "and" | "AND" => Tok::And,
                "or" | "OR" => Tok::Or,
                "not" | "NOT" => Tok::Not,
                "if" => Tok::If,
                "else" => Tok::Else,
                _ => Tok::Ident(ident),
            };
            out.push(tok);
            continue;
        }
        let next = chars.get(i + 1).copied();
        match (ch, next) {
            ('*', Some('*')) => {
                out.push(Tok::StarStar);
                i += 2;
            }
            ('/', Some('/')) => {
                out.push(Tok::SlashSlash);
                i += 2;
            }
            ('=', Some('=')) => {
                out.push(Tok::EqEq);
                i += 2;
            }
            ('!', Some('=')) => {
                out.push(Tok::NotEq);
                i += 2;
            }
            ('<', Some('=')) => {
                out.push(Tok::LtEq);
                i += 2;
            }
            ('>', Some('=')) => {
                out.push(Tok::GtEq);
                i += 2;
            }
            ('&', Some('&')) => {
                out.push(Tok::And);
                i += 2;
            }
            ('|', Some('|')) => {
                out.push(Tok::Or);
                i += 2;
            }
            ('+', _) => {
                out.push(Tok::Plus);
                i += 1;
            }
            ('-', _) => {
                out.push(Tok::Minus);
                i += 1;
            }
            ('*', _) => {
                out.push(Tok::Star);
                i += 1;
            }
            ('/', _) => {
                out.push(Tok::Slash);
                i += 1;
            }
            ('%', _) => {
                out.push(Tok::Percent);
                i += 1;
            }
            ('<', _) => {
                out.push(Tok::Lt);
                i += 1;
            }
            ('>', _) => {
                out.push(Tok::Gt);
                i += 1;
            }
            ('(', _) => {
                out.push(Tok::LParen);
                i += 1;
            }
            (')', _) => {
                out.push(Tok::RParen);
                i += 1;
            }
            (',', _) => {
                out.push(Tok::Comma);
                i += 1;
            }
            ('~', _) => {
                out.push(Tok::Tilde);
                i += 1;
            }
            ('!', _) => {
                out.push(Tok::Not);
                i += 1;
            }
            _ => return Err(format!("Unexpected character '{ch}' in formula.")),
        }
    }
    out.push(Tok::Eof);
    Ok(out)
}

#[derive(Debug, Clone)]
enum Expr {
    Num(f64),
    Bool(bool),
    Str(String),
    Ident(String),
    Unary {
        op: UnOp,
        rhs: Box<Expr>,
    },
    Binary {
        op: BinOp,
        lhs: Box<Expr>,
        rhs: Box<Expr>,
    },
    CompareChain {
        first: Box<Expr>,
        rest: Vec<(CmpOp, Expr)>,
    },
    Ternary {
        body: Box<Expr>,
        cond: Box<Expr>,
        orelse: Box<Expr>,
    },
    Call {
        name: String,
        args: Vec<Expr>,
    },
}

#[derive(Debug, Clone, Copy)]
enum UnOp {
    Pos,
    Neg,
    Not,
}

#[derive(Debug, Clone, Copy)]
enum BinOp {
    Add,
    Sub,
    Mul,
    Div,
    FloorDiv,
    Mod,
    Pow,
    And,
    Or,
}

#[derive(Debug, Clone, Copy)]
enum CmpOp {
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
}

struct FormulaParser {
    toks: Vec<Tok>,
    pos: usize,
}

impl FormulaParser {
    fn new(toks: Vec<Tok>) -> Self {
        Self { toks, pos: 0 }
    }

    fn peek(&self) -> &Tok {
        self.toks.get(self.pos).unwrap_or(&Tok::Eof)
    }

    fn next(&mut self) -> Tok {
        let t = self.peek().clone();
        if self.pos < self.toks.len() {
            self.pos += 1;
        }
        t
    }

    fn parse(&mut self) -> Result<Expr, String> {
        let e = self.parse_ternary()?;
        if *self.peek() != Tok::Eof {
            return Err(format!("Unexpected token {:?} in formula.", self.peek()));
        }
        Ok(e)
    }

    fn parse_ternary(&mut self) -> Result<Expr, String> {
        let body = self.parse_or()?;
        if *self.peek() == Tok::If {
            self.next();
            let cond = self.parse_or()?;
            if *self.peek() != Tok::Else {
                return Err("Expected 'else' in conditional expression.".to_string());
            }
            self.next();
            let orelse = self.parse_ternary()?;
            Ok(Expr::Ternary {
                body: Box::new(body),
                cond: Box::new(cond),
                orelse: Box::new(orelse),
            })
        } else {
            Ok(body)
        }
    }

    fn parse_or(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_and()?;
        while *self.peek() == Tok::Or {
            self.next();
            let rhs = self.parse_and()?;
            lhs = Expr::Binary {
                op: BinOp::Or,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_and(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_not()?;
        while *self.peek() == Tok::And {
            self.next();
            let rhs = self.parse_not()?;
            lhs = Expr::Binary {
                op: BinOp::And,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_not(&mut self) -> Result<Expr, String> {
        if matches!(self.peek(), Tok::Not | Tok::Tilde) {
            self.next();
            let rhs = self.parse_not()?;
            Ok(Expr::Unary {
                op: UnOp::Not,
                rhs: Box::new(rhs),
            })
        } else {
            self.parse_cmp()
        }
    }

    fn parse_cmp(&mut self) -> Result<Expr, String> {
        let first = self.parse_add()?;
        let mut rest = Vec::new();
        loop {
            let op = match self.peek() {
                Tok::EqEq => CmpOp::Eq,
                Tok::NotEq => CmpOp::Ne,
                Tok::Lt => CmpOp::Lt,
                Tok::LtEq => CmpOp::Le,
                Tok::Gt => CmpOp::Gt,
                Tok::GtEq => CmpOp::Ge,
                _ => break,
            };
            self.next();
            let rhs = self.parse_add()?;
            rest.push((op, rhs));
        }
        if rest.is_empty() {
            Ok(first)
        } else {
            Ok(Expr::CompareChain {
                first: Box::new(first),
                rest,
            })
        }
    }

    fn parse_add(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_mul()?;
        loop {
            let op = match self.peek() {
                Tok::Plus => BinOp::Add,
                Tok::Minus => BinOp::Sub,
                _ => break,
            };
            self.next();
            let rhs = self.parse_mul()?;
            lhs = Expr::Binary {
                op,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_mul(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_unary()?;
        loop {
            let op = match self.peek() {
                Tok::Star => BinOp::Mul,
                Tok::Slash => BinOp::Div,
                Tok::SlashSlash => BinOp::FloorDiv,
                Tok::Percent => BinOp::Mod,
                _ => break,
            };
            self.next();
            let rhs = self.parse_unary()?;
            lhs = Expr::Binary {
                op,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_unary(&mut self) -> Result<Expr, String> {
        match self.peek() {
            Tok::Plus => {
                self.next();
                Ok(Expr::Unary {
                    op: UnOp::Pos,
                    rhs: Box::new(self.parse_unary()?),
                })
            }
            Tok::Minus => {
                self.next();
                Ok(Expr::Unary {
                    op: UnOp::Neg,
                    rhs: Box::new(self.parse_unary()?),
                })
            }
            _ => self.parse_pow(),
        }
    }

    fn parse_pow(&mut self) -> Result<Expr, String> {
        let base = self.parse_primary()?;
        if *self.peek() == Tok::StarStar {
            self.next();
            let exp = self.parse_unary()?;
            Ok(Expr::Binary {
                op: BinOp::Pow,
                lhs: Box::new(base),
                rhs: Box::new(exp),
            })
        } else {
            Ok(base)
        }
    }

    fn parse_primary(&mut self) -> Result<Expr, String> {
        match self.next() {
            Tok::Num(v) => Ok(Expr::Num(v)),
            Tok::Str(s) => Ok(Expr::Str(s)),
            Tok::LParen => {
                let e = self.parse_ternary()?;
                if *self.peek() != Tok::RParen {
                    return Err("Expected ')' in formula.".to_string());
                }
                self.next();
                Ok(e)
            }
            Tok::Ident(name) => {
                if *self.peek() == Tok::LParen {
                    self.next();
                    let mut args = Vec::new();
                    if *self.peek() != Tok::RParen {
                        loop {
                            args.push(self.parse_ternary()?);
                            if *self.peek() == Tok::Comma {
                                self.next();
                            } else {
                                break;
                            }
                        }
                    }
                    if *self.peek() != Tok::RParen {
                        return Err(format!("Expected ')' after arguments to '{name}'."));
                    }
                    self.next();
                    Ok(Expr::Call { name, args })
                } else {
                    match name.as_str() {
                        "True" | "true" => Ok(Expr::Bool(true)),
                        "False" | "false" => Ok(Expr::Bool(false)),
                        "pi" => Ok(Expr::Num(std::f64::consts::PI)),
                        "e" => Ok(Expr::Num(std::f64::consts::E)),
                        "nan" | "NaN" => Ok(Expr::Num(f64::NAN)),
                        _ => Ok(Expr::Ident(name)),
                    }
                }
            }
            other => Err(format!("Unexpected token {other:?} in formula.")),
        }
    }
}

#[derive(Debug, Clone)]
pub enum FormulaValue {
    Num(Vec<f64>),
    Bool(Vec<bool>),
    Str(Vec<String>),
}

impl FormulaValue {
    fn as_num(&self) -> Result<Vec<f64>, String> {
        match self {
            FormulaValue::Num(v) => Ok(v.clone()),
            FormulaValue::Bool(b) => Ok(b.iter().map(|&x| if x { 1.0 } else { 0.0 }).collect()),
            FormulaValue::Str(s) => Ok(s
                .iter()
                .map(|t| t.trim().parse::<f64>().unwrap_or(f64::NAN))
                .collect()),
        }
    }

    fn as_bool(&self) -> Vec<bool> {
        match self {
            FormulaValue::Bool(b) => b.clone(),
            FormulaValue::Num(v) => v.iter().map(|&x| x.is_finite() && x != 0.0).collect(),
            FormulaValue::Str(s) => s.iter().map(|t| !t.is_empty()).collect(),
        }
    }

    fn as_str(&self) -> Vec<String> {
        match self {
            FormulaValue::Str(s) => s.clone(),
            FormulaValue::Num(v) => v.iter().map(|&x| format_compact_f64(x)).collect(),
            FormulaValue::Bool(b) => b
                .iter()
                .map(|&x| if x { "TRUE".into() } else { "FALSE".into() })
                .collect(),
        }
    }
}

fn col_to_formula_val(table: &DataTable, name: &str) -> Result<FormulaValue, String> {
    let col = table
        .col(name)
        .ok_or_else(|| format!("Unknown column: '{name}'"))?;
    if col.is_numeric() {
        Ok(FormulaValue::Num(col.materialize_numeric(table.row_count)))
    } else {
        let strs: Vec<String> = (0..table.row_count).map(|r| col.get_str(r)).collect();
        Ok(FormulaValue::Str(strs))
    }
}

fn safe_pow(base: f64, exp: f64) -> f64 {
    if !base.is_finite() || !exp.is_finite() || exp.abs() > 100.0 {
        f64::NAN
    } else {
        let v = base.powf(exp);
        if v.is_finite() { v } else { f64::NAN }
    }
}

fn average_rank(vals: &[f64]) -> Vec<f64> {
    let n = vals.len();
    let mut out = vec![f64::NAN; n];
    let mut idx: Vec<usize> = (0..n).filter(|&i| vals[i].is_finite()).collect();
    idx.sort_by(|&a, &b| cmp_f64_total(&vals[a], &vals[b]));
    let mut pos = 0usize;
    while pos < idx.len() {
        let v = vals[idx[pos]];
        let mut end = pos + 1;
        while end < idx.len() && vals[idx[end]] == v {
            end += 1;
        }
        let avg_rank = 0.5 * ((pos + 1 + end) as f64);
        for &oi in &idx[pos..end] {
            out[oi] = avg_rank;
        }
        pos = end;
    }
    out
}

fn safe_zscore(vals: &[f64]) -> Vec<f64> {
    let fin: Vec<f64> = vals.iter().copied().filter(|v| v.is_finite()).collect();
    if fin.is_empty() {
        return vec![f64::NAN; vals.len()];
    }
    let mu = mean_f64(&fin);
    let sd = if fin.len() > 1 {
        var_two_pass(&fin, mu, 1).sqrt()
    } else {
        0.0
    };
    vals.iter()
        .map(|&v| {
            if !v.is_finite() {
                f64::NAN
            } else if sd <= 1e-15 {
                0.0
            } else {
                (v - mu) / sd
            }
        })
        .collect()
}

fn cmp_values(op: CmpOp, lhs: &FormulaValue, rhs: &FormulaValue, n: usize) -> Vec<bool> {
    if matches!((lhs, rhs), (FormulaValue::Str(_), FormulaValue::Str(_))) {
        let ls = lhs.as_str();
        let rs = rhs.as_str();
        return (0..n)
            .map(|i| match op {
                CmpOp::Eq => ls[i] == rs[i],
                CmpOp::Ne => ls[i] != rs[i],
                CmpOp::Lt => ls[i] < rs[i],
                CmpOp::Le => ls[i] <= rs[i],
                CmpOp::Gt => ls[i] > rs[i],
                CmpOp::Ge => ls[i] >= rs[i],
            })
            .collect();
    }
    let lv = lhs.as_num().unwrap_or_else(|_| vec![f64::NAN; n]);
    let rv = rhs.as_num().unwrap_or_else(|_| vec![f64::NAN; n]);
    (0..n)
        .map(|i| {
            let (a, b) = (lv[i], rv[i]);
            match op {
                CmpOp::Eq => a == b,
                CmpOp::Ne => a != b,
                CmpOp::Lt => a < b,
                CmpOp::Le => a <= b,
                CmpOp::Gt => a > b,
                CmpOp::Ge => a >= b,
            }
        })
        .collect()
}

fn eval_expr(expr: &Expr, table: &DataTable) -> Result<FormulaValue, String> {
    let n = table.row_count;
    match expr {
        Expr::Num(v) => Ok(FormulaValue::Num(vec![*v; n])),
        Expr::Bool(b) => Ok(FormulaValue::Bool(vec![*b; n])),
        Expr::Str(s) => Ok(FormulaValue::Str(vec![s.clone(); n])),
        Expr::Ident(id) => {
            if id == "_row_" {
                Ok(FormulaValue::Num((1..=n).map(|i| i as f64).collect()))
            } else {
                col_to_formula_val(table, id)
            }
        }
        Expr::Unary { op, rhs } => {
            let rv = eval_expr(rhs, table)?;
            match op {
                UnOp::Pos => Ok(FormulaValue::Num(rv.as_num()?)),
                UnOp::Neg => Ok(FormulaValue::Num(rv.as_num()?.into_iter().map(|v| -v).collect())),
                UnOp::Not => Ok(FormulaValue::Bool(rv.as_bool().into_iter().map(|b| !b).collect())),
            }
        }
        Expr::Binary { op, lhs, rhs } => {
            let lv = eval_expr(lhs, table)?;
            let rv = eval_expr(rhs, table)?;
            match op {
                BinOp::And => {
                    let lb = lv.as_bool();
                    let rb = rv.as_bool();
                    Ok(FormulaValue::Bool((0..n).map(|i| lb[i] && rb[i]).collect()))
                }
                BinOp::Or => {
                    let lb = lv.as_bool();
                    let rb = rv.as_bool();
                    Ok(FormulaValue::Bool((0..n).map(|i| lb[i] || rb[i]).collect()))
                }
                BinOp::Add if matches!(&lv, FormulaValue::Str(_)) && matches!(&rv, FormulaValue::Str(_)) => {
                    let ls = lv.as_str();
                    let rs = rv.as_str();
                    Ok(FormulaValue::Str(
                        (0..n).map(|i| format!("{}{}", ls[i], rs[i])).collect(),
                    ))
                }
                other => {
                    let a = lv.as_num()?;
                    let b = rv.as_num()?;
                    let mut out = Vec::with_capacity(n);
                    for i in 0..n {
                        let (x, y) = (a[i], b[i]);
                        let v = match other {
                            BinOp::Add => x + y,
                            BinOp::Sub => x - y,
                            BinOp::Mul => x * y,
                            BinOp::Div => {
                                if y == 0.0 { f64::NAN } else { x / y }
                            }
                            BinOp::FloorDiv => {
                                if y == 0.0 { f64::NAN } else { (x / y).floor() }
                            }
                            BinOp::Mod => {
                                if y == 0.0 { f64::NAN } else { x.rem_euclid(y) }
                            }
                            BinOp::Pow => safe_pow(x, y),
                            BinOp::And | BinOp::Or => unreachable!(),
                        };
                        out.push(v);
                    }
                    Ok(FormulaValue::Num(out))
                }
            }
        }
        Expr::CompareChain { first, rest } => {
            let mut cur = eval_expr(first, table)?;
            let mut acc = vec![true; n];
            for (op, rhs_expr) in rest {
                let rhs = eval_expr(rhs_expr, table)?;
                let step = cmp_values(*op, &cur, &rhs, n);
                for i in 0..n {
                    acc[i] &= step[i];
                }
                cur = rhs;
            }
            Ok(FormulaValue::Bool(acc))
        }
        Expr::Ternary { body, cond, orelse } => {
            let cb = eval_expr(cond, table)?.as_bool();
            let a = eval_expr(body, table)?;
            let b = eval_expr(orelse, table)?;
            combine_where(&cb, &a, &b, n)
        }
        Expr::Call { name, args } => eval_call(name, args, table),
    }
}

fn combine_where(
    cond: &[bool],
    a: &FormulaValue,
    b: &FormulaValue,
    n: usize,
) -> Result<FormulaValue, String> {
    match (a, b) {
        (FormulaValue::Str(_), _) | (_, FormulaValue::Str(_)) => {
            let sa = a.as_str();
            let sb = b.as_str();
            Ok(FormulaValue::Str(
                (0..n)
                    .map(|i| if cond[i] { sa[i].clone() } else { sb[i].clone() })
                    .collect(),
            ))
        }
        (FormulaValue::Bool(ba), FormulaValue::Bool(bb)) => Ok(FormulaValue::Bool(
            (0..n)
                .map(|i| if cond[i] { ba[i] } else { bb[i] })
                .collect(),
        )),
        _ => {
            let na = a.as_num()?;
            let nb = b.as_num()?;
            Ok(FormulaValue::Num(
                (0..n)
                    .map(|i| if cond[i] { na[i] } else { nb[i] })
                    .collect(),
            ))
        }
    }
}

fn require_arity(name: &str, args: &[Expr], expected: usize) -> Result<(), String> {
    if args.len() != expected {
        Err(format!(
            "Function '{name}' expects {expected} argument(s), got {}.",
            args.len()
        ))
    } else {
        Ok(())
    }
}

fn eval_call(name: &str, args: &[Expr], table: &DataTable) -> Result<FormulaValue, String> {
    let n = table.row_count;
    match name {
        "col" => {
            require_arity("col", args, 1)?;
            if let Expr::Str(cname) = &args[0] {
                col_to_formula_val(table, cname)
            } else {
                Err("col(\"Column Name\") requires a single string literal.".to_string())
            }
        }
        "where" => {
            require_arity("where", args, 3)?;
            let cond = eval_expr(&args[0], table)?.as_bool();
            let a = eval_expr(&args[1], table)?;
            let b = eval_expr(&args[2], table)?;
            combine_where(&cond, &a, &b, n)
        }
        "log" => {
            require_arity("log", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(
                v.into_iter().map(|x| if x > 0.0 { x.ln() } else { f64::NAN }).collect(),
            ))
        }
        "log10" => {
            require_arity("log10", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(
                v.into_iter().map(|x| if x > 0.0 { x.log10() } else { f64::NAN }).collect(),
            ))
        }
        "log2" => {
            require_arity("log2", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(
                v.into_iter().map(|x| if x > 0.0 { x.log2() } else { f64::NAN }).collect(),
            ))
        }
        "exp" => {
            require_arity("exp", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(
                v.into_iter()
                    .map(|x| {
                        if !x.is_finite() || x.abs() > 100.0 {
                            f64::NAN
                        } else {
                            x.exp()
                        }
                    })
                    .collect(),
            ))
        }
        "sqrt" => {
            require_arity("sqrt", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(
                v.into_iter().map(|x| if x >= 0.0 { x.sqrt() } else { f64::NAN }).collect(),
            ))
        }
        "abs" => {
            require_arity("abs", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(v.into_iter().map(f64::abs).collect()))
        }
        "sin" => {
            require_arity("sin", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(v.into_iter().map(f64::sin).collect()))
        }
        "cos" => {
            require_arity("cos", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(v.into_iter().map(f64::cos).collect()))
        }
        "tan" => {
            require_arity("tan", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(v.into_iter().map(f64::tan).collect()))
        }
        "round" => {
            if args.is_empty() || args.len() > 2 {
                return Err("Function 'round' expects 1 or 2 arguments.".to_string());
            }
            let v = eval_expr(&args[0], table)?.as_num()?;
            if args.len() == 2 {
                let d = eval_expr(&args[1], table)?.as_num()?;
                Ok(FormulaValue::Num(
                    (0..n)
                        .map(|i| {
                            let scale = 10.0f64.powf(d[i].round().clamp(-12.0, 12.0));
                            (v[i] * scale).round() / scale
                        })
                        .collect(),
                ))
            } else {
                Ok(FormulaValue::Num(v.into_iter().map(f64::round).collect()))
            }
        }
        "floor" => {
            require_arity("floor", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(v.into_iter().map(f64::floor).collect()))
        }
        "ceil" => {
            require_arity("ceil", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(v.into_iter().map(f64::ceil).collect()))
        }
        "clip" => {
            require_arity("clip", args, 3)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            let lo = eval_expr(&args[1], table)?.as_num()?;
            let hi = eval_expr(&args[2], table)?.as_num()?;
            Ok(FormulaValue::Num(
                (0..n)
                    .map(|i| {
                        let x = v[i];
                        if !x.is_finite() {
                            x
                        } else {
                            let a = if lo[i].is_finite() { x.max(lo[i]) } else { x };
                            if hi[i].is_finite() { a.min(hi[i]) } else { a }
                        }
                    })
                    .collect(),
            ))
        }
        "min" => {
            if args.len() == 1 {
                let v = eval_expr(&args[0], table)?.as_num()?;
                let mn = v
                    .into_iter()
                    .filter(|x| x.is_finite())
                    .fold(f64::INFINITY, f64::min);
                Ok(FormulaValue::Num(vec![if mn.is_finite() { mn } else { f64::NAN }; n]))
            } else if args.len() == 2 {
                let a = eval_expr(&args[0], table)?.as_num()?;
                let b = eval_expr(&args[1], table)?.as_num()?;
                Ok(FormulaValue::Num(
                    (0..n)
                        .map(|i| {
                            if a[i].is_nan() || b[i].is_nan() {
                                f64::NAN
                            } else {
                                a[i].min(b[i])
                            }
                        })
                        .collect(),
                ))
            } else {
                Err("Function 'min' expects 1 or 2 arguments.".to_string())
            }
        }
        "max" => {
            if args.len() == 1 {
                let v = eval_expr(&args[0], table)?.as_num()?;
                let mx = v
                    .into_iter()
                    .filter(|x| x.is_finite())
                    .fold(f64::NEG_INFINITY, f64::max);
                Ok(FormulaValue::Num(vec![if mx.is_finite() { mx } else { f64::NAN }; n]))
            } else if args.len() == 2 {
                let a = eval_expr(&args[0], table)?.as_num()?;
                let b = eval_expr(&args[1], table)?.as_num()?;
                Ok(FormulaValue::Num(
                    (0..n)
                        .map(|i| {
                            if a[i].is_nan() || b[i].is_nan() {
                                f64::NAN
                            } else {
                                a[i].max(b[i])
                            }
                        })
                        .collect(),
                ))
            } else {
                Err("Function 'max' expects 1 or 2 arguments.".to_string())
            }
        }
        "mean" => {
            require_arity("mean", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            let fin: Vec<f64> = v.into_iter().filter(|x| x.is_finite()).collect();
            let m = if fin.is_empty() { f64::NAN } else { mean_f64(&fin) };
            Ok(FormulaValue::Num(vec![m; n]))
        }
        "std" => {
            require_arity("std", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            let fin: Vec<f64> = v.into_iter().filter(|x| x.is_finite()).collect();
            let sd = if fin.len() > 1 {
                var_two_pass(&fin, mean_f64(&fin), 1).sqrt()
            } else {
                f64::NAN
            };
            Ok(FormulaValue::Num(vec![sd; n]))
        }
        "median" => {
            require_arity("median", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            let mut fin: Vec<f64> = v.into_iter().filter(|x| x.is_finite()).collect();
            let med = if fin.is_empty() {
                f64::NAN
            } else {
                fin.sort_by(cmp_f64_total);
                quantile_sorted_linear(&fin, 0.5)
            };
            Ok(FormulaValue::Num(vec![med; n]))
        }
        "sum" => {
            require_arity("sum", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            let s: f64 = v.into_iter().filter(|x| x.is_finite()).sum();
            Ok(FormulaValue::Num(vec![s; n]))
        }
        "isnan" => {
            require_arity("isnan", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Bool(v.into_iter().map(|x| !x.is_finite()).collect()))
        }
        "fillna" => {
            if args.is_empty() || args.len() > 2 {
                return Err("Function 'fillna' expects 1 or 2 arguments.".to_string());
            }
            let v = eval_expr(&args[0], table)?.as_num()?;
            let fill = if args.len() == 2 {
                eval_expr(&args[1], table)?.as_num()?
            } else {
                vec![0.0; n]
            };
            Ok(FormulaValue::Num(
                (0..n).map(|i| if v[i].is_finite() { v[i] } else { fill[i] }).collect(),
            ))
        }
        "zscore" => {
            require_arity("zscore", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(safe_zscore(&v)))
        }
        "rank" => {
            require_arity("rank", args, 1)?;
            let v = eval_expr(&args[0], table)?.as_num()?;
            Ok(FormulaValue::Num(average_rank(&v)))
        }
        other => Err(format!("Unknown formula function: '{other}'")),
    }
}

pub fn evaluate_formula(table: &DataTable, expression: &str) -> Result<FormulaValue, String> {
    let trimmed = expression.trim();
    if trimmed.is_empty() {
        return Err("Formula expression cannot be empty.".to_string());
    }
    let toks = tokenize_formula(trimmed)?;
    let mut parser = FormulaParser::new(toks);
    let expr = parser.parse()?;
    eval_expr(&expr, table)
}

fn upsert_column(table: &mut DataTable, col: Column) {
    if let Some(pos) = table.col_index(&col.name) {
        table.columns[pos] = col;
    } else {
        table.columns.push(col);
    }
}

pub fn add_formula_column(
    table: &mut DataTable,
    name: &str,
    expression: &str,
) -> Result<(), String> {
    let col_name = name.trim();
    if col_name.is_empty() {
        return Err("Formula column name cannot be empty.".to_string());
    }
    let val = evaluate_formula(table, expression)?;
    let col = match val {
        FormulaValue::Num(v) => Column {
            name: col_name.to_string(),
            data: ColumnData::Numeric(Arc::new(v)),
            row_map: None,
            modeling_type: Some(ModelingType::Continuous),
        },
        FormulaValue::Bool(b) => {
            let strs = b.into_iter().map(|x| if x { "TRUE".into() } else { "FALSE".into() }).collect();
            let mut c = build_categorical_column(col_name.to_string(), strs);
            c.modeling_type = Some(ModelingType::Nominal);
            c
        }
        FormulaValue::Str(s) => {
            let mut c = build_categorical_column(col_name.to_string(), s);
            c.modeling_type = Some(ModelingType::Nominal);
            c
        }
    };
    upsert_column(table, col);
    Ok(())
}

// ── Column Transformations ───────────────────────────────────────────────────

pub fn convert_column_type(
    table: &mut DataTable,
    col_name: &str,
    target_type: &str,
) -> Result<(), String> {
    let pos = table
        .col_index(col_name)
        .ok_or_else(|| format!("Column not found: {col_name}"))?;
    let rc = table.row_count;
    let target = target_type.trim().to_ascii_lowercase();
    let new_col = match target.as_str() {
        "numeric" | "continuous" => {
            let vals = table.columns[pos].materialize_numeric(rc);
            Column {
                name: table.columns[pos].name.clone(),
                data: ColumnData::Numeric(Arc::new(vals)),
                row_map: None,
                modeling_type: Some(ModelingType::Continuous),
            }
        }
        "character" | "categorical" | "nominal" => {
            let strs: Vec<String> = (0..rc).map(|r| table.columns[pos].get_str(r)).collect();
            let mut c = build_categorical_column(table.columns[pos].name.clone(), strs);
            c.modeling_type = Some(ModelingType::Nominal);
            c
        }
        "ordinal" => {
            let strs: Vec<String> = (0..rc).map(|r| table.columns[pos].get_str(r)).collect();
            let mut c = build_categorical_column(table.columns[pos].name.clone(), strs);
            c.modeling_type = Some(ModelingType::Ordinal);
            c
        }
        other => return Err(format!("Unsupported target column type: {other}")),
    };
    table.columns[pos] = new_col;
    Ok(())
}

fn format_bin_edge(v: f64) -> String {
    if v == 0.0 {
        return "0".to_string();
    }
    if v.fract() == 0.0 && v.abs() < 1e9 {
        return format!("{v:.0}");
    }
    let s = format!("{v:.4}");
    s.trim_end_matches('0').trim_end_matches('.').to_string()
}

pub fn make_binning_column(
    table: &mut DataTable,
    col_name: &str,
    new_col: Option<&str>,
    method: &str,
    bins: usize,
    custom_edges: Option<&[f64]>,
    labels: Option<&[String]>,
) -> Result<String, String> {
    let col = table
        .col(col_name)
        .ok_or_else(|| format!("Column not found: {col_name}"))?;
    let out_name = new_col
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .unwrap_or_else(|| format!("{col_name} (Binned)"));
    let vals = col.materialize_numeric(table.row_count);
    let mut fin: Vec<f64> = vals.iter().copied().filter(|v| v.is_finite()).collect();
    if vals.is_empty() || fin.is_empty() {
        let mut c = build_categorical_column(out_name.clone(), vec![String::new(); vals.len()]);
        c.modeling_type = Some(ModelingType::Ordinal);
        upsert_column(table, c);
        return Ok(out_name);
    }
    fin.sort_by(cmp_f64_total);

    let mut edges: Vec<f64> = if let Some(ce) = custom_edges {
        let mut v: Vec<f64> = ce.iter().copied().filter(|x| x.is_finite()).collect();
        v.sort_by(cmp_f64_total);
        v.dedup_by(|a, b| (*a - *b).abs() <= 1e-12);
        v
    } else {
        let k = bins.max(2);
        if method.trim().eq_ignore_ascii_case("quantile") {
            let mut v = Vec::with_capacity(k + 1);
            for i in 0..=k {
                v.push(quantile_sorted_linear(&fin, i as f64 / k as f64));
            }
            v.dedup_by(|a, b| (*a - *b).abs() <= 1e-12);
            v
        } else {
            let vmin = fin[0];
            let vmax = fin[fin.len() - 1];
            if vmax <= vmin {
                vec![vmin - 0.5, vmax + 0.5]
            } else {
                (0..=k)
                    .map(|i| vmin + (vmax - vmin) * (i as f64 / k as f64))
                    .collect()
            }
        }
    };

    if edges.len() < 2 {
        edges = vec![fin[0] - 0.5, fin[fin.len() - 1] + 0.5];
    }

    let n_bins = edges.len() - 1;
    let bin_labels: Vec<String> = match labels {
        Some(lbl) if lbl.len() == n_bins => lbl.to_vec(),
        _ => (0..n_bins)
            .map(|i| {
                let close = if i + 1 == n_bins { ']' } else { ')' };
                format!("[{}, {}{close}", format_bin_edge(edges[i]), format_bin_edge(edges[i + 1]))
            })
            .collect(),
    };

    let mut out = Vec::with_capacity(vals.len());
    for &v in &vals {
        if !v.is_finite() {
            out.push(String::new());
            continue;
        }
        // searchsorted right - 1 clamped to [0, n_bins - 1]
        let pos = edges.partition_point(|&e| e <= v);
        let idx = pos.saturating_sub(1).min(n_bins - 1);
        out.push(bin_labels[idx].clone());
    }

    let mut c = build_categorical_column(out_name.clone(), out);
    c.modeling_type = Some(ModelingType::Ordinal);
    upsert_column(table, c);
    Ok(out_name)
}

pub fn standardize_column(
    table: &mut DataTable,
    col_name: &str,
    new_col: Option<&str>,
    method: &str,
) -> Result<String, String> {
    let col = table
        .col(col_name)
        .ok_or_else(|| format!("Column not found: {col_name}"))?;
    let vals = col.materialize_numeric(table.row_count);
    let m = method.trim().to_ascii_lowercase();
    let (out, suffix) = match m.as_str() {
        "zscore" | "z-score" | "" => (safe_zscore(&vals), "Z-Score"),
        "minmax" | "min-max" => {
            let fin: Vec<f64> = vals.iter().copied().filter(|v| v.is_finite()).collect();
            let v = if fin.is_empty() {
                vec![f64::NAN; vals.len()]
            } else {
                let lo = fin.iter().copied().fold(f64::INFINITY, f64::min);
                let hi = fin.iter().copied().fold(f64::NEG_INFINITY, f64::max);
                let span = hi - lo;
                vals.iter()
                    .map(|&x| {
                        if !x.is_finite() {
                            f64::NAN
                        } else if span <= 1e-15 {
                            0.0
                        } else {
                            (x - lo) / span
                        }
                    })
                    .collect()
            };
            (v, "MinMax")
        }
        "robust" => {
            let mut fin: Vec<f64> = vals.iter().copied().filter(|v| v.is_finite()).collect();
            let v = if fin.is_empty() {
                vec![f64::NAN; vals.len()]
            } else {
                fin.sort_by(cmp_f64_total);
                let med = quantile_sorted_linear(&fin, 0.5);
                let iqr = quantile_sorted_linear(&fin, 0.75) - quantile_sorted_linear(&fin, 0.25);
                vals.iter()
                    .map(|&x| {
                        if !x.is_finite() {
                            f64::NAN
                        } else if iqr <= 1e-15 {
                            0.0
                        } else {
                            (x - med) / iqr
                        }
                    })
                    .collect()
            };
            (v, "Robust")
        }
        "rank" => (average_rank(&vals), "Rank"),
        other => return Err(format!("Unsupported standardization method: {other}")),
    };

    let out_name = new_col
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .unwrap_or_else(|| format!("{col_name} ({suffix})"));
    upsert_column(
        table,
        Column {
            name: out_name.clone(),
            data: ColumnData::Numeric(Arc::new(out)),
            row_map: None,
            modeling_type: Some(ModelingType::Continuous),
        },
    );
    Ok(out_name)
}

pub fn select_where(
    table: &mut DataTable,
    expression: &str,
    mode: &str,
) -> Result<(usize, usize, usize, usize, usize), String> {
    let mask = evaluate_formula(table, expression)?.as_bool();
    let matched = mask.iter().filter(|&&b| b).count();
    match mode.trim().to_ascii_lowercase().as_str() {
        "add" => {
            for (r, &m) in mask.iter().enumerate() {
                if m {
                    table.row_state[r] |= ROW_SELECTED;
                }
            }
        }
        "subtract" => {
            for (r, &m) in mask.iter().enumerate() {
                if m {
                    table.row_state[r] &= !ROW_SELECTED;
                }
            }
        }
        _ => {
            for (r, &m) in mask.iter().enumerate() {
                if m {
                    table.row_state[r] |= ROW_SELECTED;
                } else {
                    table.row_state[r] &= !ROW_SELECTED;
                }
            }
        }
    }
    let (s, e, h, l) = table.row_state_counts();
    Ok((matched, s, e, h, l))
}

// ── Table-Level Reshape & Combine Ops (all propagating specs) ────────────────

pub fn subset_table(
    table: &DataTable,
    indices: Option<&[usize]>,
    selected_only: bool,
    active_only: bool,
    cols: Option<&[String]>,
    output_name: &str,
) -> DataTable {
    let idxs: Vec<usize> = match indices {
        Some(list) => list.iter().copied().filter(|&i| i < table.row_count).collect(),
        None => (0..table.row_count)
            .filter(|&r| {
                let st = table.row_state[r];
                if selected_only && st & ROW_SELECTED == 0 {
                    return false;
                }
                if active_only && st & (ROW_EXCLUDED | ROW_HIDDEN) != 0 {
                    return false;
                }
                true
            })
            .collect(),
    };

    let selected_cols: Vec<&Column> = match cols {
        Some(list) if !list.is_empty() => list.iter().filter_map(|n| table.col(n)).collect(),
        _ => table.columns.iter().collect(),
    };

    let out_cols: Vec<Column> = selected_cols
        .into_iter()
        .map(|c| c.materialize_subset(&idxs))
        .collect();
    let out_state: Vec<u8> = idxs.iter().map(|&r| table.row_state[r]).collect();
    let name = if output_name.trim().is_empty() {
        format!("{} (Subset)", table.name)
    } else {
        output_name.trim().to_string()
    };
    DataTable {
        name,
        columns: out_cols,
        row_count: idxs.len(),
        stack_depth: table.stack_depth,
        parent_id: None,
        root_id: None,
        specs: table.specs.clone(),
        row_state: out_state,
    }
}

pub fn sort_table(
    table: &DataTable,
    sort_cols: &[String],
    ascending: bool,
    output_name: &str,
) -> Result<DataTable, String> {
    let cols: Vec<&Column> = sort_cols.iter().filter_map(|n| table.col(n)).collect();
    if cols.is_empty() {
        return Err("Select at least one valid column to sort by.".to_string());
    }
    let mut order: Vec<usize> = (0..table.row_count).collect();
    order.sort_by(|&a, &b| {
        for c in &cols {
            let ord = if c.is_numeric() {
                let va = c.get_f64(a);
                let vb = c.get_f64(b);
                match (va.is_finite(), vb.is_finite()) {
                    (true, true) => {
                        let cmp = cmp_f64_total(&va, &vb);
                        if ascending { cmp } else { cmp.reverse() }
                    }
                    (true, false) => std::cmp::Ordering::Less,
                    (false, true) => std::cmp::Ordering::Greater,
                    (false, false) => std::cmp::Ordering::Equal,
                }
            } else {
                let sa = c.get_str(a);
                let sb = c.get_str(b);
                match (sa.is_empty(), sb.is_empty()) {
                    (false, false) => {
                        let cmp = sa.cmp(&sb);
                        if ascending { cmp } else { cmp.reverse() }
                    }
                    (false, true) => std::cmp::Ordering::Less,
                    (true, false) => std::cmp::Ordering::Greater,
                    (true, true) => std::cmp::Ordering::Equal,
                }
            };
            if ord != std::cmp::Ordering::Equal {
                return ord;
            }
        }
        a.cmp(&b)
    });

    let name = if output_name.trim().is_empty() {
        format!("{} (Sorted)", table.name)
    } else {
        output_name.trim().to_string()
    };
    Ok(subset_table(table, Some(&order), false, false, None, &name))
}

pub fn join_tables(
    left: &DataTable,
    right: &DataTable,
    left_on: &str,
    right_on: &str,
    how: &str,
    output_name: &str,
) -> Result<DataTable, String> {
    let lcol = left
        .col(left_on)
        .ok_or_else(|| format!("Left join key not found: {left_on}"))?;
    let rcol = right
        .col(right_on)
        .ok_or_else(|| format!("Right join key not found: {right_on}"))?;

    let mut r_index: IndexMap<String, Vec<usize>> = IndexMap::new();
    for r in 0..right.row_count {
        r_index.entry(rcol.get_str(r)).or_default().push(r);
    }

    let how_low = how.trim().to_ascii_lowercase();
    let mut pairs: Vec<(Option<usize>, Option<usize>)> = Vec::new();
    let mut matched_right = vec![false; right.row_count];

    for lr in 0..left.row_count {
        let key = lcol.get_str(lr);
        if let Some(rrs) = r_index.get(&key) {
            for &rr in rrs {
                matched_right[rr] = true;
                pairs.push((Some(lr), Some(rr)));
            }
        } else if how_low == "left" || how_low == "outer" {
            pairs.push((Some(lr), None));
        }
    }
    if how_low == "right" || how_low == "outer" {
        for (rr, &seen) in matched_right.iter().enumerate() {
            if !seen {
                pairs.push((None, Some(rr)));
            }
        }
    }

    let mut used = HashSet::new();
    let mut out_cols = Vec::with_capacity(left.columns.len() + right.columns.len());
    for lc in &left.columns {
        let name = disambiguate_name(&used, &lc.name);
        used.insert(name.clone());
        match &lc.data {
            ColumnData::Numeric(_) => {
                let vals = pairs
                    .iter()
                    .map(|(lo, _)| lo.map(|r| lc.get_f64(r)).unwrap_or(f64::NAN))
                    .collect();
                out_cols.push(Column {
                    name,
                    data: ColumnData::Numeric(Arc::new(vals)),
                    row_map: None,
                    modeling_type: lc.modeling_type,
                });
            }
            ColumnData::Categorical { .. } => {
                let strs = pairs
                    .iter()
                    .map(|(lo, _)| lo.map(|r| lc.get_str(r)).unwrap_or_default())
                    .collect();
                let mut c = build_categorical_column(name, strs);
                c.modeling_type = lc.modeling_type;
                out_cols.push(c);
            }
        }
    }

    for rc in &right.columns {
        if left_on == right_on && rc.name == right_on && how_low != "outer" && how_low != "right" {
            continue;
        }
        let base = if used.contains(&rc.name) {
            format!("{}_right", rc.name)
        } else {
            rc.name.clone()
        };
        let name = disambiguate_name(&used, &base);
        used.insert(name.clone());
        match &rc.data {
            ColumnData::Numeric(_) => {
                let vals = pairs
                    .iter()
                    .map(|(_, ro)| ro.map(|r| rc.get_f64(r)).unwrap_or(f64::NAN))
                    .collect();
                out_cols.push(Column {
                    name,
                    data: ColumnData::Numeric(Arc::new(vals)),
                    row_map: None,
                    modeling_type: rc.modeling_type,
                });
            }
            ColumnData::Categorical { .. } => {
                let strs = pairs
                    .iter()
                    .map(|(_, ro)| ro.map(|r| rc.get_str(r)).unwrap_or_default())
                    .collect();
                let mut c = build_categorical_column(name, strs);
                c.modeling_type = rc.modeling_type;
                out_cols.push(c);
            }
        }
    }

    let mut specs = left.specs.clone();
    for (k, v) in &right.specs {
        specs.entry(k.clone()).or_insert_with(|| v.clone());
    }
    let out_state: Vec<u8> = pairs
        .iter()
        .map(|(lo, _)| lo.map(|r| left.row_state[r]).unwrap_or(0))
        .collect();
    let name = if output_name.trim().is_empty() {
        format!("{} + {}", left.name, right.name)
    } else {
        output_name.trim().to_string()
    };
    Ok(DataTable {
        name,
        columns: out_cols,
        row_count: pairs.len(),
        stack_depth: left.stack_depth,
        parent_id: None,
        root_id: None,
        specs,
        row_state: out_state,
    })
}

pub fn concat_tables(tables: &[&DataTable], output_name: &str) -> Result<DataTable, String> {
    if tables.is_empty() {
        return Err("Provide at least one table to concatenate.".to_string());
    }
    let mut col_order: IndexMap<String, (bool, Option<ModelingType>)> = IndexMap::new();
    let mut specs = IndexMap::new();
    let mut total_rows = 0usize;

    for t in tables {
        total_rows += t.row_count;
        for c in &t.columns {
            col_order
                .entry(c.name.clone())
                .and_modify(|e| {
                    if !c.is_numeric() {
                        e.0 = false;
                    }
                })
                .or_insert((c.is_numeric(), c.modeling_type));
        }
        for (k, v) in &t.specs {
            specs.entry(k.clone()).or_insert_with(|| v.clone());
        }
    }

    let mut out_cols = Vec::with_capacity(col_order.len());
    for (cname, (is_num, mtype)) in col_order {
        if is_num {
            let mut vals = Vec::with_capacity(total_rows);
            for t in tables {
                if let Some(c) = t.col(&cname) {
                    for r in 0..t.row_count {
                        vals.push(c.get_f64(r));
                    }
                } else {
                    vals.extend(std::iter::repeat_n(f64::NAN, t.row_count));
                }
            }
            out_cols.push(Column {
                name: cname,
                data: ColumnData::Numeric(Arc::new(vals)),
                row_map: None,
                modeling_type: mtype.or(Some(ModelingType::Continuous)),
            });
        } else {
            let mut strs = Vec::with_capacity(total_rows);
            for t in tables {
                if let Some(c) = t.col(&cname) {
                    for r in 0..t.row_count {
                        strs.push(c.get_str(r));
                    }
                } else {
                    strs.extend(std::iter::repeat_n(String::new(), t.row_count));
                }
            }
            let mut c = build_categorical_column(cname, strs);
            c.modeling_type = mtype;
            out_cols.push(c);
        }
    }

    let mut out_state = Vec::with_capacity(total_rows);
    for t in tables {
        out_state.extend_from_slice(&t.row_state);
    }

    let name = if output_name.trim().is_empty() {
        format!("{} (Concat)", tables[0].name)
    } else {
        output_name.trim().to_string()
    };
    Ok(DataTable {
        name,
        columns: out_cols,
        row_count: total_rows,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs,
        row_state: out_state,
    })
}

pub fn split_table(
    table: &DataTable,
    split_by: &str,
    split_col: &str,
    group_cols: &[String],
    agg: &str,
    output_name: &str,
) -> Result<DataTable, String> {
    let sb = table
        .col(split_by)
        .ok_or_else(|| format!("split_by column not found: {split_by}"))?;
    let sc = table
        .col(split_col)
        .ok_or_else(|| format!("split_col column not found: {split_col}"))?;
    let gcols: Vec<&Column> = group_cols
        .iter()
        .filter(|n| n.as_str() != split_by && n.as_str() != split_col)
        .filter_map(|n| table.col(n))
        .collect();

    let active_rows: Vec<usize> = (0..table.row_count)
        .filter(|&r| table.row_state[r] & (ROW_EXCLUDED | ROW_HIDDEN) == 0)
        .collect();

    let mut split_keys: Vec<String> = Vec::new();
    let mut split_set = HashSet::new();
    for &r in &active_rows {
        let k = sb.get_str(r);
        if split_set.insert(k.clone()) {
            split_keys.push(k);
        }
    }

    let is_num = sc.is_numeric();
    let agg_mode = agg.trim().to_ascii_lowercase();

    let mut used = HashSet::new();
    let mut row_keys_order: Vec<Vec<String>> = Vec::new();
    let mut cells: HashMap<(usize, String), Vec<usize>> = HashMap::new();

    if gcols.is_empty() {
        let mut seq_map: HashMap<String, usize> = HashMap::new();
        for &r in &active_rows {
            let sk = sb.get_str(r);
            let seq = seq_map.entry(sk.clone()).or_insert(0);
            let ridx = *seq;
            *seq += 1;
            while row_keys_order.len() <= ridx {
                row_keys_order.push(Vec::new());
            }
            cells.entry((ridx, sk)).or_default().push(r);
        }
    } else {
        let mut gmap: IndexMap<Vec<String>, usize> = IndexMap::new();
        for &r in &active_rows {
            let gk: Vec<String> = gcols.iter().map(|c| c.get_str(r)).collect();
            let next_id = gmap.len();
            let ridx = *gmap.entry(gk.clone()).or_insert_with(|| {
                row_keys_order.push(gk);
                next_id
            });
            cells.entry((ridx, sb.get_str(r))).or_default().push(r);
        }
    }

    let n_out = row_keys_order.len();
    let mut out_cols = Vec::with_capacity(gcols.len() + split_keys.len());
    for (gi, gc) in gcols.iter().enumerate() {
        let name = disambiguate_name(&used, &gc.name);
        used.insert(name.clone());
        let strs: Vec<String> = row_keys_order.iter().map(|k| k[gi].clone()).collect();
        out_cols.push(build_categorical_column(name, strs));
    }

    for sk in split_keys {
        let base = if sk.is_empty() { "(Missing)" } else { sk.as_str() };
        let name = disambiguate_name(&used, base);
        used.insert(name.clone());
        if is_num {
            let mut vals = Vec::with_capacity(n_out);
            for ridx in 0..n_out {
                let v = if let Some(rs) = cells.get(&(ridx, sk.clone())) {
                    let mut nums: Vec<f64> = rs
                        .iter()
                        .map(|&r| sc.get_f64(r))
                        .filter(|x| x.is_finite())
                        .collect();
                    if nums.is_empty() {
                        f64::NAN
                    } else {
                        match agg_mode.as_str() {
                            "mean" | "avg" => mean_f64(&nums),
                            "sum" => nums.iter().sum(),
                            "min" => nums.into_iter().fold(f64::INFINITY, f64::min),
                            "max" => nums.into_iter().fold(f64::NEG_INFINITY, f64::max),
                            "median" => {
                                nums.sort_by(cmp_f64_total);
                                quantile_sorted_linear(&nums, 0.5)
                            }
                            _ => nums[0],
                        }
                    }
                } else {
                    f64::NAN
                };
                vals.push(v);
            }
            out_cols.push(Column {
                name,
                data: ColumnData::Numeric(Arc::new(vals)),
                row_map: None,
                modeling_type: Some(ModelingType::Continuous),
            });
        } else {
            let strs: Vec<String> = (0..n_out)
                .map(|ridx| {
                    cells
                        .get(&(ridx, sk.clone()))
                        .and_then(|rs| rs.first())
                        .map(|&r| sc.get_str(r))
                        .unwrap_or_default()
                })
                .collect();
            out_cols.push(build_categorical_column(name, strs));
        }
    }

    let name = if output_name.trim().is_empty() {
        format!("{} (Split)", table.name)
    } else {
        output_name.trim().to_string()
    };
    Ok(DataTable {
        name,
        columns: out_cols,
        row_count: n_out,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs: table.specs.clone(),
        row_state: vec![0u8; n_out],
    })
}

pub fn transpose_table(
    table: &DataTable,
    label_col: Option<&str>,
    cols: Option<&[String]>,
    output_name: &str,
) -> DataTable {
    let active: Vec<usize> = (0..table.row_count)
        .filter(|&r| table.row_state[r] & (ROW_EXCLUDED | ROW_HIDDEN) == 0)
        .collect();
    let lcol = label_col.filter(|s| !s.is_empty()).and_then(|n| table.col(n));
    let target_cols: Vec<&Column> = match cols {
        Some(list) if !list.is_empty() => list
            .iter()
            .filter(|n| label_col != Some(n.as_str()))
            .filter_map(|n| table.col(n))
            .collect(),
        _ => table
            .columns
            .iter()
            .filter(|c| label_col != Some(c.name.as_str()))
            .collect(),
    };

    let n_out = target_cols.len();
    let mut used = HashSet::new();
    used.insert("Label".to_string());
    let mut out_cols = Vec::with_capacity(active.len() + 1);
    out_cols.push(build_categorical_column(
        "Label".to_string(),
        target_cols.iter().map(|c| c.name.clone()).collect(),
    ));

    for (pos, &r) in active.iter().enumerate() {
        let base = match lcol {
            Some(lc) => {
                let s = lc.get_str(r);
                if s.is_empty() {
                    format!("Row {}", pos + 1)
                } else {
                    s
                }
            }
            None => format!("Row {}", pos + 1),
        };
        let cname = disambiguate_name(&used, &base);
        used.insert(cname.clone());
        let vals: Vec<String> = target_cols.iter().map(|c| c.get_str(r)).collect();
        out_cols.push(build_categorical_column(cname, vals));
    }

    let name = if output_name.trim().is_empty() {
        format!("{} (Transposed)", table.name)
    } else {
        output_name.trim().to_string()
    };
    DataTable {
        name,
        columns: out_cols,
        row_count: n_out,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs: table.specs.clone(),
        row_state: vec![0u8; n_out],
    }
}

pub fn summary_table(
    table: &DataTable,
    group_cols: &[String],
    value_cols: &[String],
    stats: &[String],
    output_name: &str,
) -> Result<DataTable, String> {
    let gcols: Vec<&Column> = group_cols.iter().filter_map(|n| table.col(n)).collect();
    let vcols: Vec<&Column> = value_cols.iter().filter_map(|n| table.col(n)).collect();
    if vcols.is_empty() {
        return Err("Select at least one valid value column for summary.".to_string());
    }
    let default_stats = vec![
        "count".to_string(),
        "mean".to_string(),
        "std".to_string(),
        "median".to_string(),
        "min".to_string(),
        "max".to_string(),
        "q25".to_string(),
        "q75".to_string(),
    ];
    let stat_list = if stats.is_empty() {
        &default_stats
    } else {
        stats
    };

    let active: Vec<usize> = (0..table.row_count)
        .filter(|&r| table.row_state[r] & (ROW_EXCLUDED | ROW_HIDDEN) == 0)
        .collect();

    let mut groups: IndexMap<Vec<String>, Vec<usize>> = IndexMap::new();
    if gcols.is_empty() {
        groups.insert(Vec::new(), active);
    } else {
        for r in active {
            let key: Vec<String> = gcols.iter().map(|c| c.get_str(r)).collect();
            groups.entry(key).or_default().push(r);
        }
    }

    let n_out = groups.len();
    let keys_list: Vec<Vec<String>> = groups.keys().cloned().collect();
    let rows_list: Vec<Vec<usize>> = groups.into_values().collect();

    let mut out_cols = Vec::with_capacity(gcols.len() + vcols.len() * stat_list.len());
    for (gi, gc) in gcols.iter().enumerate() {
        let strs: Vec<String> = keys_list.iter().map(|k| k[gi].clone()).collect();
        out_cols.push(build_categorical_column(gc.name.clone(), strs));
    }

    for vc in &vcols {
        for st in stat_list {
            let slow = st.trim().to_ascii_lowercase();
            let col_label = format!("{}({})", st.to_ascii_uppercase(), vc.name);
            let mut vals = Vec::with_capacity(n_out);
            for rs in &rows_list {
                let mut fin: Vec<f64> = rs
                    .iter()
                    .map(|&r| vc.get_f64(r))
                    .filter(|x| x.is_finite())
                    .collect();
                let v = if slow == "count" || slow == "n" {
                    fin.len() as f64
                } else if fin.is_empty() {
                    f64::NAN
                } else {
                    match slow.as_str() {
                        "mean" | "avg" => mean_f64(&fin),
                        "std" | "sd" => {
                            if fin.len() > 1 {
                                var_two_pass(&fin, mean_f64(&fin), 1).sqrt()
                            } else {
                                f64::NAN
                            }
                        }
                        "median" => {
                            fin.sort_by(cmp_f64_total);
                            quantile_sorted_linear(&fin, 0.5)
                        }
                        "min" => fin.into_iter().fold(f64::INFINITY, f64::min),
                        "max" => fin.into_iter().fold(f64::NEG_INFINITY, f64::max),
                        "q25" | "q1" => {
                            fin.sort_by(cmp_f64_total);
                            quantile_sorted_linear(&fin, 0.25)
                        }
                        "q75" | "q3" => {
                            fin.sort_by(cmp_f64_total);
                            quantile_sorted_linear(&fin, 0.75)
                        }
                        "iqr" => {
                            fin.sort_by(cmp_f64_total);
                            quantile_sorted_linear(&fin, 0.75) - quantile_sorted_linear(&fin, 0.25)
                        }
                        "sum" => fin.iter().sum(),
                        _ => f64::NAN,
                    }
                };
                vals.push(v);
            }
            out_cols.push(Column {
                name: col_label,
                data: ColumnData::Numeric(Arc::new(vals)),
                row_map: None,
                modeling_type: Some(ModelingType::Continuous),
            });
        }
    }

    let name = if output_name.trim().is_empty() {
        format!("{} (Summary)", table.name)
    } else {
        output_name.trim().to_string()
    };
    Ok(DataTable {
        name,
        columns: out_cols,
        row_count: n_out,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs: table.specs.clone(),
        row_state: vec![0u8; n_out],
    })
}
