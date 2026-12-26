"""Pure-NumPy statistical, smoothing, density, SPC quality, and geometry algorithms."""

from stats_engine.density import empirical_cdf, histogram_bins, kde_1d, kde_2d, normal_pdf
from stats_engine.descriptive import DescriptiveStats, describe, group_summary, quantiles
from stats_engine.geometry import (
    hexbin_aggregate,
    hit_test_nearest,
    lttb_downsample,
    points_in_box,
    points_in_polygon,
    spatial_bucket_2d,
)
from stats_engine.quality import (
    IMRResult,
    VariabilityResult,
    XbarRResult,
    get_spc_constants,
    imr_chart,
    variability_stats,
    xbar_r_chart,
)
from stats_engine.regression import (
    OLSResult,
    cubic_spline_smooth,
    exponential_smoothing,
    kernel_smooth,
    loess_smooth,
    moving_average,
    ols_linear,
)

__all__ = [
    "DescriptiveStats",
    "describe",
    "quantiles",
    "group_summary",
    "OLSResult",
    "ols_linear",
    "moving_average",
    "exponential_smoothing",
    "kernel_smooth",
    "loess_smooth",
    "cubic_spline_smooth",
    "histogram_bins",
    "kde_1d",
    "kde_2d",
    "normal_pdf",
    "empirical_cdf",
    "XbarRResult",
    "IMRResult",
    "VariabilityResult",
    "get_spc_constants",
    "xbar_r_chart",
    "imr_chart",
    "variability_stats",
    "lttb_downsample",
    "spatial_bucket_2d",
    "hexbin_aggregate",
    "points_in_box",
    "points_in_polygon",
    "hit_test_nearest",
]
