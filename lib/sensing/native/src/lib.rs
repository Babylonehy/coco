//! Rust (PyO3) native acceleration module for coco sensing.
//!
//! Provides fast 64x36 grayscale grid frame diffing with region masking and
//! GIL-releasing BGRA/RGB-to-JPEG encoding.

pub mod diff;
pub mod jpeg;

#[cfg(feature = "python")]
mod python_bindings {
    use pyo3::exceptions::PyValueError;
    use pyo3::prelude::*;
    use pyo3::types::PyBytes;

    use crate::diff::{
        compute_grayscale_grid as rs_compute_grayscale_grid, diff_frames as rs_diff_frames,
        diff_grayscale_grids as rs_diff_grayscale_grids, RegionMask,
    };
    use crate::jpeg::encode_jpeg as rs_encode_jpeg;

    fn parse_pixel_format(pixel_format: &str) -> PyResult<bool> {
        match pixel_format.to_ascii_lowercase().as_str() {
            "rgb" => Ok(false),
            "bgra" => Ok(true),
            other => Err(PyValueError::new_err(format!(
                "Unsupported pixel_format {other:?}; expected 'rgb' or 'bgra'"
            ))),
        }
    }

    fn parse_masks(masks: Option<Vec<(f32, f32, f32, f32)>>) -> Vec<RegionMask> {
        masks
            .unwrap_or_default()
            .into_iter()
            .map(|(x, y, w, h)| RegionMask::new(x, y, w, h))
            .collect()
    }

    #[pyfunction]
    #[pyo3(signature = (data, width, height, pixel_format="rgb"))]
    fn compute_grayscale_grid<'py>(
        py: Python<'py>,
        data: &[u8],
        width: usize,
        height: usize,
        pixel_format: &str,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let is_bgra = parse_pixel_format(pixel_format)?;
        let grid = py
            .allow_threads(|| rs_compute_grayscale_grid(data, width, height, is_bgra))
            .map_err(PyValueError::new_err)?;
        Ok(PyBytes::new(py, &grid))
    }

    #[pyfunction]
    #[pyo3(signature = (prev_grid, curr_grid, masks=None, cell_threshold=12))]
    fn diff_grayscale_grids(
        py: Python<'_>,
        prev_grid: &[u8],
        curr_grid: &[u8],
        masks: Option<Vec<(f32, f32, f32, f32)>>,
        cell_threshold: u8,
    ) -> PyResult<(f32, Option<(f32, f32, f32, f32)>, usize, usize)> {
        let parsed_masks = parse_masks(masks);
        let result = py
            .allow_threads(|| {
                rs_diff_grayscale_grids(prev_grid, curr_grid, &parsed_masks, cell_threshold)
            })
            .map_err(PyValueError::new_err)?;
        Ok((
            result.change_ratio,
            result.changed_rect,
            result.changed_cells,
            result.total_active_cells,
        ))
    }

    #[pyfunction]
    #[pyo3(signature = (prev_data, curr_data, width, height, pixel_format="rgb", masks=None, cell_threshold=12))]
    #[allow(clippy::too_many_arguments)]
    fn diff_frames(
        py: Python<'_>,
        prev_data: &[u8],
        curr_data: &[u8],
        width: usize,
        height: usize,
        pixel_format: &str,
        masks: Option<Vec<(f32, f32, f32, f32)>>,
        cell_threshold: u8,
    ) -> PyResult<(f32, Option<(f32, f32, f32, f32)>, usize, usize)> {
        let is_bgra = parse_pixel_format(pixel_format)?;
        let parsed_masks = parse_masks(masks);
        let result = py
            .allow_threads(|| {
                rs_diff_frames(
                    prev_data,
                    curr_data,
                    width,
                    height,
                    is_bgra,
                    &parsed_masks,
                    cell_threshold,
                )
            })
            .map_err(PyValueError::new_err)?;
        Ok((
            result.change_ratio,
            result.changed_rect,
            result.changed_cells,
            result.total_active_cells,
        ))
    }

    #[pyfunction]
    #[pyo3(signature = (data, width, height, pixel_format="rgb", quality=70))]
    fn encode_jpeg<'py>(
        py: Python<'py>,
        data: &[u8],
        width: u16,
        height: u16,
        pixel_format: &str,
        quality: u8,
    ) -> PyResult<Bound<'py, PyBytes>> {
        let is_bgra = parse_pixel_format(pixel_format)?;
        let encoded = py
            .allow_threads(|| rs_encode_jpeg(data, width, height, is_bgra, quality))
            .map_err(PyValueError::new_err)?;
        Ok(PyBytes::new(py, &encoded))
    }

    #[pymodule]
    fn _sensing_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add("GRID_WIDTH", crate::diff::GRID_WIDTH)?;
        m.add("GRID_HEIGHT", crate::diff::GRID_HEIGHT)?;
        m.add_function(wrap_pyfunction!(compute_grayscale_grid, m)?)?;
        m.add_function(wrap_pyfunction!(diff_grayscale_grids, m)?)?;
        m.add_function(wrap_pyfunction!(diff_frames, m)?)?;
        m.add_function(wrap_pyfunction!(encode_jpeg, m)?)?;
        Ok(())
    }
}
