/* trapbench - MPW tool: the cost of ABCore's trap patches (legacy PoC P3).
 *
 *   trapbench [calls=20000] [rounds=5]
 *
 * Times <calls> GetResource('CODE', 1) - the tool's own segment, already loaded, so the call itself is cheap and the
 * patch's share shows - and the same number of GetResource('STR ', -16396), a type the recorder filters out early,
 * in <rounds> rounds, and prints the best round of each in ticks. Run it with ABCore disarmed, armed with the A5
 * filter on another program (every call takes the reject path) and armed with no filter (every CODE call is written
 * to the ring) - the differences are the patch's cost per call. SpinCursor between rounds: other processes run.
 *
 * Build (MPW, LIBS = "<disk>:Interfaces&Libraries:Libraries:"):
 *   SC -model far trapbench.c -o trapbench.o
 *   Link -model far -t MPST -c "MPS " -o trapbench trapbench.o "{LIBS}Libraries:MacRuntime.o" ∂
 *        "{LIBS}Libraries:IntEnv.o" "{LIBS}Libraries:Interface.o" "{LIBS}Libraries:ToolLibs.o" ∂
 *        "{LIBS}CLibraries:StdCLib.o"
 */
#include <Resources.h>
#include <Events.h>
#include <CursorCtl.h>
#include <stdio.h>
#include <stdlib.h>

static long Best(ResType t, short id, long calls, int rounds)
{
    long best = 0x7FFFFFFFL, i, t0, dt;
    int r;
    for (r = 0; r < rounds; r++) {
        SpinCursor(1);
        t0 = TickCount();
        for (i = 0; i < calls; i++)
            (void)GetResource(t, id);
        dt = TickCount() - t0;
        if (dt < best) best = dt;
    }
    return best;
}

int main(int argc, char *argv[])
{
    long calls = argc > 1 ? atol(argv[1]) : 20000L;
    int rounds = argc > 2 ? atoi(argv[2]) : 5;
    InitCursorCtl(NULL);
    printf("calls=%ld rounds=%d code_ticks=%ld str_ticks=%ld\n", calls, rounds,
           Best('CODE', 1, calls, rounds), Best('STR ', -16396, calls, rounds));
    return 0;
}
