use pyo3::prelude::*;
use pyo3::types::PyDict;
use rustc_hash::FxHashSet;

#[pyclass]
pub struct SchemaDiffEngine;

fn opt_str(info: &Bound<'_, PyDict>, key: &str) -> PyResult<Option<String>> {
    match info.get_item(key)? {
        Some(v) if !v.is_none() => Ok(Some(v.extract::<String>()?)),
        _ => Ok(None),
    }
}

fn opt_bool(info: &Bound<'_, PyDict>, key: &str, default: bool) -> PyResult<bool> {
    match info.get_item(key)? {
        Some(v) if !v.is_none() => v.is_truthy(),
        _ => Ok(default),
    }
}

/// Column DDL for callers that do not pass a precomputed `column_ddl`
/// (the Python layer always does; this keeps older call sites working).
fn fallback_column_ddl(name: &str, info: &Bound<'_, PyDict>, dialect: &str) -> PyResult<String> {
    let dtype = opt_str(info, "data_type")?.unwrap_or_else(|| "TEXT".to_string());
    let nullable = opt_bool(info, "nullable", true)?;
    let pk = opt_bool(info, "primary_key", false)?;
    let auto_increment = opt_bool(info, "auto_increment", pk)?;

    if pk && auto_increment {
        return Ok(match dialect {
            "mysql" => format!("{} INT AUTO_INCREMENT PRIMARY KEY", name),
            "postgres" | "postgresql" => format!("{} SERIAL PRIMARY KEY", name),
            _ => format!("{} INTEGER PRIMARY KEY AUTOINCREMENT", name),
        });
    }
    let mut ddl = format!("{} {}", name, dtype);
    if pk {
        ddl.push_str(" PRIMARY KEY NOT NULL");
    } else if !nullable {
        ddl.push_str(" NOT NULL");
    }
    if let Some(default_sql) = opt_str(info, "default_sql")? {
        ddl.push_str(" DEFAULT ");
        ddl.push_str(&default_sql);
    }
    Ok(ddl)
}

#[pymethods]
impl SchemaDiffEngine {
    #[new]
    pub fn new() -> Self {
        Self
    }

    /// Compares model metadata against database introspection table structure.
    /// Returns (upgrade_statements, downgrade_statements).
    ///
    /// Columns keep model declaration order (dicts are ordered), so the output
    /// is deterministic. Downgrade statements are in reverse order.
    pub fn diff_table(
        &self,
        table_name: &str,
        model_fields: &Bound<'_, PyDict>,
        db_columns: &Bound<'_, PyDict>,
        dialect: &str,
    ) -> PyResult<(Vec<String>, Vec<String>)> {
        // (name, CREATE TABLE definition, ADD COLUMN definition)
        let mut expected: Vec<(String, String, String)> = Vec::with_capacity(model_fields.len());
        for (k, v) in model_fields.iter() {
            let name = k.extract::<String>()?;
            let info = v.downcast::<PyDict>()?;
            let create = match opt_str(info, "column_ddl")? {
                Some(ddl) => ddl,
                None => fallback_column_ddl(&name, info, dialect)?,
            };
            let add = opt_str(info, "add_column_ddl")?.unwrap_or_else(|| create.clone());
            expected.push((name, create, add));
        }

        let mut actual: Vec<(String, String)> = Vec::with_capacity(db_columns.len());
        for (k, v) in db_columns.iter() {
            let dtype = v.extract::<String>().unwrap_or_default();
            actual.push((k.extract::<String>()?, dtype));
        }

        let mut upgrade = Vec::new();
        let mut downgrade = Vec::new();

        // Table doesn't exist in DB -> Create Table
        if actual.is_empty() {
            let defs: Vec<&str> = expected
                .iter()
                .map(|(_, create, _)| create.as_str())
                .collect();
            upgrade.push(format!(
                "CREATE TABLE IF NOT EXISTS {} ({});",
                table_name,
                defs.join(", ")
            ));
            downgrade.push(format!("DROP TABLE IF EXISTS {};", table_name));
            return Ok((upgrade, downgrade));
        }

        let actual_names: FxHashSet<&str> = actual.iter().map(|(n, _)| n.as_str()).collect();
        let expected_names: FxHashSet<&str> = expected.iter().map(|(n, _, _)| n.as_str()).collect();

        // Columns in the model but not in the DB -> ADD COLUMN
        for (name, _, add) in &expected {
            if !actual_names.contains(name.as_str()) {
                upgrade.push(format!("ALTER TABLE {} ADD COLUMN {};", table_name, add));
                downgrade.push(format!("ALTER TABLE {} DROP COLUMN {};", table_name, name));
            }
        }

        // Columns in the DB but no longer in the model -> DROP COLUMN
        for (name, dtype) in &actual {
            if !expected_names.contains(name.as_str()) {
                upgrade.push(format!("ALTER TABLE {} DROP COLUMN {};", table_name, name));
                downgrade.push(format!(
                    "ALTER TABLE {} ADD COLUMN {} {};",
                    table_name, name, dtype
                ));
            }
        }

        downgrade.reverse();
        Ok((upgrade, downgrade))
    }
}
