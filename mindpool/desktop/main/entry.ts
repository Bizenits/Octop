/**
 * Mindpool desktop entry.
 *
 * Decides personal or work mode (./setup), then starts the upstream Octop
 * desktop shell unchanged. Import order matters: setup must run first, before
 * the shell reads OCTOP_HOME and before `app` is ready.
 */
import "./setup";
import "../../../desktop/src/main/index";
