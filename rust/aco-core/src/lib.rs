//! Pure-Rust core engine for Auto Charting Tool (shared by PyO3 Desktop and WASM Web).
#![forbid(unsafe_code)]

pub mod bm;
pub mod clean;
pub mod cpk_fa;
pub mod flatness;
pub mod geometry;
pub mod io;
pub mod mapping;
pub mod ops;
pub mod pptx_report;
pub mod spec_parser;
pub mod stats;
pub mod table;
pub mod topsub;
