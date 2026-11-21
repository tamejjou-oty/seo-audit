pub mod engine_bridge;

use std::sync::Arc;
use tauri::Manager;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  tauri::Builder::default()
    .setup(|app| {
      if cfg!(debug_assertions) {
        app.handle().plugin(
          tauri_plugin_log::Builder::default()
            .level(log::LevelFilter::Info)
            .build(),
        )?;
      }

      // Initialize managed EngineSupervisor
      let supervisor = Arc::new(engine_bridge::EngineSupervisor::new(app.handle().clone()));
      app.manage(supervisor);

      Ok(())
    })
    .invoke_handler(tauri::generate_handler![
      engine_bridge::init_engine,
      engine_bridge::get_system_status,
      engine_bridge::start_audit,
      engine_bridge::cancel_audit,
    ])
    .run(tauri::generate_context!())
    .expect("error while building tauri application");
}
