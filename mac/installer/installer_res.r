/*
 * AppleBridge Installer resources.
 * A normal FOREGROUND app: a window + the Standard File picker. isHighLevelEventAware
 * so it is a good Apple Event citizen (and can be quit cleanly), matching the rest of
 * the suite. It only PROBES the TCP stack via Gestalt — it never opens Open Transport.
 */

#include "Types.r"

resource 'SIZE' (-1) {
    reserved,
    acceptSuspendResumeEvents,
    reserved,
    canBackground,
    doesActivateOnFGSwitch,
    backgroundAndForeground,
    dontGetFrontClicks,
    ignoreChildDiedEvents,
    is32BitCompatible,
    isHighLevelEventAware,
    localAndRemoteHLEvents,
    notStationeryAware,
    reserved,
    reserved,
    reserved,
    reserved,
    2 * 1024 * 1024,    /* preferred: 2 MB */
    1024 * 1024         /* minimum: 1 MB */
};


/* About box (Apple menu > About AppleBridge Installer…, 2026-12-01). The
   copyright line used to sit in the window above the buttons; the HIG keeps
   it here. ^0 = program name, ^1 = version from 'vers' 1. */
resource 'DITL' (303, purgeable) {
    {
        {112, 262, 132, 332}, Button { enabled, "OK" };
        {12, 20, 102, 332}, StaticText { disabled,
            "^0\nVersion ^1\n\n© 2026 the Loetluemmel®\n— and Claude, his friend" };
    }
};

resource 'ALRT' (303, purgeable) {
    {0, 0, 144, 344}, 303,
    { OK, visible, silent, OK, visible, silent,
      OK, visible, silent, OK, visible, silent },
    alertPositionMainScreen
};
