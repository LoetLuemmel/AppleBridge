/* Install FoxPro Beaker - resources. A normal foreground app that yields
   (WaitNextEvent), so the AppleBridge daemon keeps running during a copy. */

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
    notHighLevelEventAware,
    onlyLocalHLEvents,
    notStationeryAware,
    reserved,
    reserved,
    reserved,
    reserved,
    1024 * 1024,
    640 * 1024
};

resource 'vers' (1) {
    0x01, 0x00, release, 0x00, verUS,
    "1.0",
    "1.0, FoxPro Beaker 2.5b installer (AppleBridge, 2026-12-16)"
};
