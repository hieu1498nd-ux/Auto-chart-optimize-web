//! Spec table text parser, COS # range expander with OCR confusion recovery,
//! and safe arithmetic spec formula evaluator. Mirrors `spec_ocr.py`.

use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ParsedSpecRow {
    #[serde(rename = "Start Point")]
    pub start_point: String,
    #[serde(rename = "End Point")]
    pub end_point: String,
    #[serde(rename = "USL")]
    pub usl: String,
    #[serde(rename = "Target")]
    pub target: String,
    #[serde(rename = "LSL")]
    pub lsl: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ParsedSpecResult {
    pub rows: Vec<ParsedSpecRow>,
    pub warnings: Vec<String>,
}

// ── Safe arithmetic spec formula evaluator ───────────────────────────────────

struct SpecExprParser<'a> {
    bytes: &'a [u8],
    pos: usize,
}

impl<'a> SpecExprParser<'a> {
    fn new(input: &'a str) -> Self {
        Self {
            bytes: input.as_bytes(),
            pos: 0,
        }
    }

    fn skip_ws(&mut self) {
        while self.pos < self.bytes.len() && self.bytes[self.pos].is_ascii_whitespace() {
            self.pos += 1;
        }
    }

    fn peek(&mut self) -> Option<u8> {
        self.skip_ws();
        self.bytes.get(self.pos).copied()
    }

    fn parse_expr(&mut self) -> Result<f64, ()> {
        let mut lhs = self.parse_term()?;
        loop {
            match self.peek() {
                Some(b'+') => {
                    self.pos += 1;
                    lhs += self.parse_term()?;
                }
                Some(b'-') => {
                    self.pos += 1;
                    lhs -= self.parse_term()?;
                }
                _ => break,
            }
        }
        Ok(lhs)
    }

    fn parse_term(&mut self) -> Result<f64, ()> {
        let mut lhs = self.parse_unary()?;
        loop {
            match self.peek() {
                Some(b'*') => {
                    if self.bytes.get(self.pos + 1) == Some(&b'*') {
                        break;
                    }
                    self.pos += 1;
                    lhs *= self.parse_unary()?;
                }
                Some(b'/') => {
                    self.pos += 1;
                    let rhs = self.parse_unary()?;
                    if rhs.abs() < 1e-15 {
                        return Err(());
                    }
                    lhs /= rhs;
                }
                _ => break,
            }
        }
        Ok(lhs)
    }

    fn parse_unary(&mut self) -> Result<f64, ()> {
        match self.peek() {
            Some(b'+') => {
                self.pos += 1;
                self.parse_unary()
            }
            Some(b'-') => {
                self.pos += 1;
                Ok(-self.parse_unary()?)
            }
            _ => self.parse_power(),
        }
    }

    fn parse_power(&mut self) -> Result<f64, ()> {
        let base = self.parse_primary()?;
        self.skip_ws();
        if self.bytes.get(self.pos) == Some(&b'*') && self.bytes.get(self.pos + 1) == Some(&b'*') {
            self.pos += 2;
            let exp = self.parse_unary()?;
            if exp.abs() > 100.0 || !exp.is_finite() {
                return Err(());
            }
            let v = base.powf(exp);
            if v.is_finite() {
                Ok(v)
            } else {
                Err(())
            }
        } else {
            Ok(base)
        }
    }

    fn parse_primary(&mut self) -> Result<f64, ()> {
        match self.peek() {
            Some(b'(') => {
                self.pos += 1;
                let v = self.parse_expr()?;
                if self.peek() != Some(b')') {
                    return Err(());
                }
                self.pos += 1;
                Ok(v)
            }
            Some(b'0'..=b'9') | Some(b'.') => {
                let start = self.pos;
                let mut seen_dot = false;
                while self.pos < self.bytes.len() {
                    let b = self.bytes[self.pos];
                    if b.is_ascii_digit() {
                        self.pos += 1;
                    } else if b == b'.' && !seen_dot {
                        seen_dot = true;
                        self.pos += 1;
                    } else {
                        break;
                    }
                }
                // Optional scientific exponent
                if self.pos < self.bytes.len()
                    && (self.bytes[self.pos] == b'e' || self.bytes[self.pos] == b'E')
                {
                    let save = self.pos;
                    self.pos += 1;
                    if self.pos < self.bytes.len()
                        && (self.bytes[self.pos] == b'+' || self.bytes[self.pos] == b'-')
                    {
                        self.pos += 1;
                    }
                    let exp_start = self.pos;
                    while self.pos < self.bytes.len() && self.bytes[self.pos].is_ascii_digit() {
                        self.pos += 1;
                    }
                    if self.pos == exp_start {
                        self.pos = save;
                    }
                }
                let s = std::str::from_utf8(&self.bytes[start..self.pos]).map_err(|_| ())?;
                let v = s.parse::<f64>().map_err(|_| ())?;
                if v.is_finite() {
                    Ok(v)
                } else {
                    Err(())
                }
            }
            _ => Err(()),
        }
    }
}

/// Evaluate a spec cell string (plain float or `=0.56+0.44` arithmetic formula), rounded to 6 decimals.
pub fn evaluate_spec_formula(text: &str) -> Option<f64> {
    let raw = text.trim();
    if raw.is_empty() {
        return None;
    }
    let expr = if let Some(rest) = raw.strip_prefix('=') {
        rest.trim()
    } else if let Ok(v) = raw.parse::<f64>() {
        return if v.is_finite() {
            Some(round_6(v))
        } else {
            None
        };
    } else {
        raw
    };
    if expr.is_empty() {
        return None;
    }
    let mut parser = SpecExprParser::new(expr);
    let val = parser.parse_expr().ok()?;
    parser.skip_ws();
    if parser.pos != parser.bytes.len() || !val.is_finite() {
        return None;
    }
    Some(round_6(val))
}

#[inline]
fn round_6(v: f64) -> f64 {
    let r = (v * 1_000_000.0).round() / 1_000_000.0;
    if r == 0.0 {
        0.0
    } else {
        r
    }
}

fn format_g(v: f64) -> String {
    let r = round_6(v);
    if r == 0.0 {
        return "0".to_string();
    }
    if r.fract() == 0.0 && r.abs() < 1e12 {
        return format!("{r:.0}");
    }
    let s = format!("{r:.6}");
    s.trim_end_matches('0').trim_end_matches('.').to_string()
}

// ── COS # OCR confusion recovery & range expansion ───────────────────────────

fn is_prefix_char(ch: char) -> bool {
    ch.is_ascii_digit() || matches!(ch, 'I' | 'L' | '|' | 'O' | 'Q')
}

fn map_prefix_char(ch: char) -> char {
    match ch {
        'I' | 'L' | '|' => '1',
        'O' | 'Q' => '0',
        other => other,
    }
}

fn suffix_confusions(ch: char) -> &'static [char] {
    match ch {
        '8' => &['B'],
        '0' => &['U', 'D', 'O', 'Q'],
        '6' => &['G'],
        '5' => &['S'],
        '1' => &['I', 'L'],
        '2' => &['Z'],
        '4' => &['A'],
        _ => &[],
    }
}

fn is_valid_cos_code(s: &str) -> bool {
    let bytes = s.as_bytes();
    let mut digits = 0usize;
    while digits < bytes.len() && bytes[digits].is_ascii_digit() {
        digits += 1;
    }
    let letters = bytes.len() - digits;
    (1..=2).contains(&digits)
        && (1..=3).contains(&letters)
        && bytes[digits..].iter().all(|b| b.is_ascii_uppercase())
}

fn is_cos_token_slice(s: &str) -> bool {
    let chars: Vec<char> = s.chars().collect();
    if chars.len() < 2 || chars.len() > 5 {
        return false;
    }
    // Match [0-9IL|OQ]{1,2}[A-Z0-9]{1,3}
    for pref_len in [2usize, 1] {
        if chars.len() > pref_len
            && chars.len() - pref_len <= 3
            && chars[..pref_len].iter().all(|&c| is_prefix_char(c))
            && chars[pref_len..]
                .iter()
                .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit())
        {
            return true;
        }
    }
    false
}

fn indel_ratio_unit(a: &str, b: &str) -> f64 {
    if a.is_empty() && b.is_empty() {
        return 1.0;
    }
    let ac: Vec<char> = a.chars().collect();
    let bc: Vec<char> = b.chars().collect();
    let (short, long) = if ac.len() <= bc.len() {
        (&ac, &bc)
    } else {
        (&bc, &ac)
    };
    let mut prev = vec![0usize; short.len() + 1];
    let mut cur = vec![0usize; short.len() + 1];
    for &lc in long {
        cur[0] = 0;
        for (j, &sc) in short.iter().enumerate() {
            if lc == sc {
                cur[j + 1] = prev[j] + 1;
            } else {
                cur[j + 1] = prev[j + 1].max(cur[j]);
            }
        }
        std::mem::swap(&mut prev, &mut cur);
    }
    let lcs = prev[short.len()];
    (2.0 * lcs as f64) / ((ac.len() + bc.len()) as f64)
}

fn cartesian_expand_suffix(prefix: &str, suffix: &str) -> Vec<String> {
    let mut results = vec![prefix.to_string()];
    for ch in suffix.chars() {
        let opts = suffix_confusions(ch);
        let mut next = Vec::new();
        if opts.is_empty() {
            for r in &results {
                let mut s = r.clone();
                s.push(ch);
                next.push(s);
            }
        } else {
            for r in &results {
                for &oc in opts {
                    let mut s = r.clone();
                    s.push(oc);
                    next.push(s);
                }
            }
        }
        results = next;
    }
    results
}

pub fn normalize_cos_code(
    code: &str,
    known_codes: Option<&[String]>,
    expected_prefix: Option<&str>,
    after_code: Option<&str>,
) -> String {
    let raw: String = code
        .to_uppercase()
        .chars()
        .filter(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || *c == '|')
        .collect();
    if raw.len() < 3 {
        return raw;
    }

    let known_upper: HashMap<String, String> = known_codes
        .map(|ks| ks.iter().map(|k| (k.to_uppercase(), k.clone())).collect())
        .unwrap_or_default();

    let chars: Vec<char> = raw.chars().collect();

    // 1. Fused 1-stroke leading prefix like 'ICG', '1CG', '|CG' when expected prefix is 2 digits (e.g. "11")
    if chars.len() == 3
        && is_prefix_char(chars[0])
        && chars[1].is_ascii_uppercase()
        && chars[2].is_ascii_uppercase()
    {
        let lead_ch = map_prefix_char(chars[0]);
        let tail: String = chars[1..3].iter().collect();
        if !known_upper.is_empty() {
            if let Some(ep) = expected_prefix {
                let cand = format!("{ep}{tail}");
                if let Some(orig) = known_upper.get(&cand) {
                    return orig.clone();
                }
            }
            let matches: Vec<&String> = known_upper
                .iter()
                .filter(|(ku, _)| ku.ends_with(&tail) && ku.starts_with(lead_ch))
                .map(|(_, orig)| orig)
                .collect();
            if matches.len() == 1 {
                return matches[0].clone();
            }
        }
        if let Some(ep) = expected_prefix {
            if ep.len() == 2 && ep.contains(lead_ch) {
                return format!("{ep}{tail}");
            }
        }
    }

    // 2. Two prefix chars + 1..3 suffix chars
    let cand = if (3..=5).contains(&chars.len())
        && is_prefix_char(chars[0])
        && is_prefix_char(chars[1])
        && chars[2..].iter().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit())
    {
        let prefix: String = [map_prefix_char(chars[0]), map_prefix_char(chars[1])]
            .into_iter()
            .collect();
        let suffix: String = chars[2..].iter().collect();
        if suffix.chars().any(|c| c.is_ascii_digit()) {
            let expanded = cartesian_expand_suffix(&prefix, &suffix);
            if !known_upper.is_empty() {
                let hits: Vec<&String> = expanded
                    .iter()
                    .filter(|c| known_upper.contains_key(*c))
                    .collect();
                if !hits.is_empty() {
                    if let Some(after) = after_code {
                        let aup = after.to_uppercase();
                        if let Some(gt) = hits.iter().find(|c| ***c > aup) {
                            return known_upper[*gt].clone();
                        }
                    }
                    return known_upper[hits[0]].clone();
                }
            }
            if let Some(after) = after_code {
                let aup = after.to_uppercase();
                if let Some(gt) = expanded.iter().find(|c| **c > aup) {
                    return gt.clone();
                }
            }
            expanded.into_iter().next().unwrap_or(raw)
        } else {
            format!("{prefix}{suffix}")
        }
    } else {
        raw
    };

    if !known_upper.is_empty() {
        if let Some(orig) = known_upper.get(&cand) {
            return orig.clone();
        }
        let mut best: Option<(&str, f64)> = None;
        for (ku, orig) in &known_upper {
            let score = indel_ratio_unit(&cand, ku);
            if score >= 0.72 && best.is_none_or(|(_, bs)| score > bs) {
                best = Some((orig.as_str(), score));
            }
        }
        if let Some((orig, _)) = best {
            return orig.to_string();
        }
    }
    cand
}

fn collapse_pipe_separators(text: &str) -> String {
    // Replace only whitespace-delimited ` | ` (multiple spaces + `|` + multiple spaces) with single space.
    // Never strip leading `|` inside `|1BU`!
    let chars: Vec<char> = text.chars().collect();
    let mut out = String::with_capacity(chars.len());
    let mut i = 0usize;
    while i < chars.len() {
        if chars[i] == '|' && i > 0 && chars[i - 1].is_whitespace() {
            let mut j = i + 1;
            if j < chars.len() && chars[j].is_whitespace() {
                while j < chars.len() && chars[j].is_whitespace() {
                    j += 1;
                }
                if !out.ends_with(' ') {
                    out.push(' ');
                }
                i = j;
                continue;
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

fn normalize_dashes(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let mut out = String::with_capacity(chars.len());
    let mut i = 0usize;
    while i < chars.len() {
        if matches!(chars[i], '-' | '–' | '—') {
            while out.ends_with(' ') || out.ends_with('\t') {
                out.pop();
            }
            out.push('-');
            i += 1;
            while i < chars.len() && (chars[i] == ' ' || chars[i] == '\t') {
                i += 1;
            }
            continue;
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

fn tokenize_cos_parts(cleaned: &str) -> Vec<(usize, usize, String)> {
    // Split into contiguous tokens of [A-Z0-9|] while tracking byte spans.
    let mut tokens = Vec::new();
    let bytes = cleaned.as_bytes();
    let mut i = 0usize;
    while i < bytes.len() {
        let b = bytes[i];
        if b.is_ascii_uppercase() || b.is_ascii_digit() || b == b'|' {
            let start = i;
            i += 1;
            while i < bytes.len() {
                let nb = bytes[i];
                if nb.is_ascii_uppercase() || nb.is_ascii_digit() || nb == b'|' {
                    i += 1;
                } else {
                    break;
                }
            }
            tokens.push((start, i, cleaned[start..i].to_string()));
        } else {
            i += 1;
        }
    }
    tokens
}

pub fn expand_cos_codes(
    text: &str,
    known_codes: Option<&[String]>,
) -> Vec<(String, String)> {
    let step1 = text.to_uppercase().replace([';', ':'], ",");
    let step2 = collapse_pipe_separators(&step1);
    let cleaned = normalize_dashes(&step2);

    let tokens = tokenize_cos_parts(&cleaned);

    // Detect dominant 2-digit prefix in row (e.g., "11" from "11BA-11BM")
    let mut prefix_counts: HashMap<String, usize> = HashMap::new();
    for (_, _, tok) in &tokens {
        let b = tok.as_bytes();
        if (3..=5).contains(&b.len())
            && b[0].is_ascii_digit()
            && b[1].is_ascii_digit()
            && b[2..].iter().all(|c| c.is_ascii_uppercase())
        {
            *prefix_counts.entry(tok[..2].to_string()).or_insert(0) += 1;
        }
    }
    let expected_prefix = prefix_counts
        .into_iter()
        .max_by_key(|(_, cnt)| *cnt)
        .map(|(pf, _)| pf);

    let mut pairs = Vec::new();
    let mut consumed = vec![false; tokens.len()];
    let mut prev_end: Option<String> = None;

    // Pass 1: Ranges `tok-tok`
    let mut i = 0usize;
    while i + 1 < tokens.len() {
        let (_, e1, ref t1) = tokens[i];
        let (s2, _, ref t2) = tokens[i + 1];
        if s2 == e1 + 1
            && cleaned.as_bytes().get(e1) == Some(&b'-')
            && is_cos_token_slice(t1)
            && is_cos_token_slice(t2)
        {
            let s_code = normalize_cos_code(
                t1,
                known_codes,
                expected_prefix.as_deref(),
                prev_end.as_deref(),
            );
            // If row lacked an explicit 2-digit prefix (e.g. standalone "|1BU | -ICG"),
            // borrow the normalized 2-digit prefix of s_code for the end code.
            let inferred_ep = expected_prefix.as_deref().or_else(|| {
                let sb = s_code.as_bytes();
                if sb.len() >= 3 && sb[0].is_ascii_digit() && sb[1].is_ascii_digit() {
                    Some(&s_code[..2])
                } else {
                    None
                }
            });
            let e_code = normalize_cos_code(t2, known_codes, inferred_ep, Some(&s_code));
            if is_valid_cos_code(&s_code) && is_valid_cos_code(&e_code) {
                consumed[i] = true;
                consumed[i + 1] = true;
                prev_end = Some(e_code.clone());
                pairs.push((s_code, e_code));
                i += 2;
                continue;
            }
        }
        i += 1;
    }

    // Pass 2: Standalone singles
    for (idx, (_, _, tok)) in tokens.iter().enumerate() {
        if consumed[idx] || !is_cos_token_slice(tok) {
            continue;
        }
        let code = normalize_cos_code(
            tok,
            known_codes,
            expected_prefix.as_deref(),
            prev_end.as_deref(),
        );
        if is_valid_cos_code(&code) {
            prev_end = Some(code.clone());
            pairs.push((code.clone(), code));
        }
    }

    pairs
}

// ── Trailing 3-number spec triplet scanner ───────────────────────────────────

fn is_number_token(s: &str) -> bool {
    let b = s.as_bytes();
    if b.is_empty() {
        return false;
    }
    let start = if b[0] == b'+' || b[0] == b'-' { 1 } else { 0 };
    if start >= b.len() {
        return false;
    }
    let mut digits = 0usize;
    let mut dots = 0usize;
    for &c in &b[start..] {
        if c.is_ascii_digit() {
            digits += 1;
        } else if c == b'.' && dots == 0 {
            dots += 1;
        } else {
            return false;
        }
    }
    digits > 0
}

fn find_trailing_triplet(line: &str) -> Option<(usize, f64, f64, f64)> {
    // Split line by whitespace or `|` while recording byte start of each non-empty token.
    let bytes = line.as_bytes();
    let mut toks: Vec<(usize, &str)> = Vec::new();
    let mut i = 0usize;
    while i < bytes.len() {
        while i < bytes.len() && (bytes[i].is_ascii_whitespace() || bytes[i] == b'|') {
            i += 1;
        }
        let start = i;
        while i < bytes.len() && !bytes[i].is_ascii_whitespace() && bytes[i] != b'|' {
            i += 1;
        }
        if i > start {
            toks.push((start, &line[start..i]));
        }
    }
    if toks.len() < 3 {
        return None;
    }
    let (s3, t3) = toks[toks.len() - 3];
    let (_, t4) = toks[toks.len() - 2];
    let (_, t5) = toks[toks.len() - 1];
    if is_number_token(t3) && is_number_token(t4) && is_number_token(t5) {
        let c3 = t3.parse::<f64>().ok()?;
        let c4 = t4.parse::<f64>().ok()?;
        let c5 = t5.parse::<f64>().ok()?;
        if c3.is_finite() && c4.is_finite() && c5.is_finite() {
            return Some((s3, c3, c4, c5));
        }
    }
    None
}

fn compute_bounds_from_triplet(c3: f64, c4: f64, c5: f64, layout: &str) -> (f64, f64, f64) {
    if layout == "minus_nom_plus" {
        let nom = c4;
        let lsl = round_6(nom - c3.abs());
        let usl = round_6(nom + c5.abs());
        (usl, nom, lsl)
    } else {
        // nom_plus_minus: Col3 = Nominal, Col4 = +TOL -> USL, Col5 = -TOL -> LSL
        let nom = c3;
        let usl = round_6(nom + c4.abs());
        let lsl = round_6(nom - c5.abs());
        (usl, nom, lsl)
    }
}

pub fn parse_spec_table_text(
    raw_text: &str,
    mode: &str,
    known_codes: Option<&[String]>,
) -> ParsedSpecResult {
    let lines: Vec<&str> = raw_text
        .lines()
        .map(str::trim)
        .filter(|ln| !ln.is_empty())
        .collect();
    let mut rows = Vec::new();
    let mut warnings = Vec::new();

    let requested = mode.trim().to_ascii_lowercase();
    let detected_layout = if requested == "auto" {
        let head = lines
            .iter()
            .take(4)
            .copied()
            .collect::<Vec<_>>()
            .join(" ")
            .to_uppercase();
        if let (Some(i_nom), Some(i_plus), Some(i_minus)) =
            (head.find("NOMINAL"), head.find("+TOL"), head.find("-TOL"))
        {
            if i_minus < i_nom && i_nom < i_plus {
                "minus_nom_plus"
            } else {
                "nom_plus_minus"
            }
        } else {
            "nom_plus_minus"
        }
    } else if requested == "minus_nom_plus" {
        "minus_nom_plus"
    } else {
        "nom_plus_minus"
    };

    let mut buf = String::new();
    for ln in lines {
        let upper = ln.to_uppercase();
        if upper.contains("DESCRIPTION")
            || upper.contains("NOMINAL")
            || upper.contains("+TOL")
            || upper.contains("-TOL")
            || upper.contains("COS #")
        {
            continue;
        }
        if buf.is_empty() {
            buf.push_str(ln);
        } else {
            buf.push(' ');
            buf.push_str(ln);
        }

        if let Some((prefix_end, c3, c4, c5)) = find_trailing_triplet(&buf) {
            let (usl, nom, lsl) = compute_bounds_from_triplet(c3, c4, c5, detected_layout);
            let prefix = buf[..prefix_end].trim();
            let mut pairs = expand_cos_codes(prefix, known_codes);
            if pairs.is_empty() {
                warnings.push(format!("No COS # code detected in line: '{prefix}'"));
                pairs.push((String::new(), String::new()));
            }
            for (sp, ep) in pairs {
                rows.push(ParsedSpecRow {
                    start_point: sp,
                    end_point: ep,
                    usl: format_g(usl),
                    target: format_g(nom),
                    lsl: format_g(lsl),
                });
            }
            buf.clear();
        }
    }

    if !buf.is_empty() {
        warnings.push(format!("Trailing unparsed line without 3 numeric spec values: '{buf}'"));
    }

    ParsedSpecResult { rows, warnings }
}
