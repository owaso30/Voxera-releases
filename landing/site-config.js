/**
 * Change this if the Worker is deployed under a different host.
 * landing/index.html loads this before DOM init to set upgrade links.
 */
window.VOXERA_API_ORIGIN = "https://voxera-api.owaso.workers.dev";

/** Set to true when the Windows download button should be active. */
window.VOXERA_DOWNLOADS_ENABLED = true;

/** When false, “Upgrade to Pro” links are disabled sitewide (no OAuth URL). */
window.VOXERA_UPGRADE_PRO_ENABLED = true;

/** Optional: pin Windows URL and skip GitHub resolution. */
window.VOXERA_DOWNLOAD_WIN_URL = "https://github.com/owaso30/Voxera-releases/releases/download/v1.0.0/Voxera-Setup-1.0.0.exe";
