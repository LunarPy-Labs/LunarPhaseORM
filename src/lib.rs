mod migration_diff;

use migration_diff::SchemaDiffEngine;
use pyo3::prelude::*;

#[pymodule]
fn _lunarphase_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<SchemaDiffEngine>()?;
    Ok(())
}
