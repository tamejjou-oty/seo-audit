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
            engine_bridge::pause_audit,
            engine_bridge::resume_audit,
            engine_bridge::list_projects,
            engine_bridge::list_audit_runs,
            engine_bridge::get_audit_details,
            engine_bridge::generate_report,
            engine_bridge::open_report_file,
            engine_bridge::save_report_file,
            engine_bridge::list_pages,
            engine_bridge::list_issues,
            engine_bridge::get_page_details,
            engine_bridge::list_links,
            engine_bridge::export_data,
            engine_bridge::compare_audit_runs,
            engine_bridge::export_comparison,
            engine_bridge::discover_keywords,
            engine_bridge::list_keywords,
            engine_bridge::export_keywords,
            engine_bridge::import_keyword_metrics,
            engine_bridge::import_serp_snapshots,
            engine_bridge::analyze_serp,
            engine_bridge::compute_organic_visibility,
            engine_bridge::add_competitor,
            engine_bridge::analyze_competitors,
            engine_bridge::analyze_keyword_gap,
            engine_bridge::import_backlinks,
            engine_bridge::analyze_backlinks,
            engine_bridge::build_seo_strategy,
            engine_bridge::optimize_page_content,
            engine_bridge::check_ollama_status,
            engine_bridge::extract_page_keywords,
            engine_bridge::v2_engine_action,
            engine_bridge::delete_project,
            engine_bridge::delete_audit_run,
        ])
        .run(tauri::generate_context!())
        .expect("error while building tauri application");
}
