/*
 * AppleBridge daemon icon family + Finder bundle (creator 'ABrg').
 *
 * PHOTOGRAPHIC (0.8d59, 2026-11-30): a Macintosh SE/30 photograph in front of a
 * San Francisco-Oakland Bay Bridge suspension tower, in the style of mid-90s
 * Photoshop / StuffIt Expander icons. Chosen by the operator on the dev2019
 * desktop over the hand-drawn pixel family (0.8d57) and eight earlier drafts.
 *
 * How it was made (sources, scripts and the exact build command are in
 * mac/art/photo-icon/): the SE/30 cut out of its photo with a hand-traced
 * polygon, lit like StuffIt Expander (natural platinum, highlight upper left,
 * dark rim on the shadow side); the bridge from a HAER photograph, coloured
 * dark navy, its tower and main cable re-drawn bold so they survive 32 px; the
 * whole reduced to the Mac 8-bit system palette (no dither). The 16x16 is a
 * separate design (bold tower, cables and deck, the case lifted); its 1-bit
 * version is drawn by hand, the 32x32 1-bit one is the colour icon's dark parts
 * plus an outline along the mask.
 *
 * LICENCE OF THIS ARTWORK: CC BY-SA 2.5, because it adapts "Se30.jpg" by
 * Danamania (Wikimedia Commons, CC BY-SA 2.5). The bridge photograph is public
 * domain (HAER, Library of Congress). See mac/art/photo-icon/ATTRIBUTION.md.
 * This licence covers the icon resources only, not the AppleBridge code.
 *
 * Preview, icl8 (B blue, # dark, o mid, - light, . outside the mask):
 *   ................................
 *   ................................
 *   ................................
 *   .........-BB....................
 *   ........BBBBBB..................
 *   ......BBBBBBBBBB................
 *   ...BBBBB..BB.BBBBB-.............
 *   BBBBBo.-BBBB...-BBBBB...........
 *   BBB-...B-BBBB...B.oBBBB-........
 *   -......B..BB..-...B.-BBBBB-.....
 *   .......B.-BB.....B.....BBBBBB-..
 *   .......BBBBB......B.B.....BBBBBB
 *   .....--------------..B.B.....BBB
 *   ....ooooo--------oo-....B.B.....
 *   ....ooooo-ooooo--ooo.......B.B..
 *   ....ooooo-oooooooo-B..B....B..B.
 *   BBBBooooo-oooooooo-B--B---.-..B.
 *   BBBBooooo-o#oooooo-BBBBBBBBBBBBB
 *   BoBBooooooo##ooooo-BBBBBBBBBBBBB
 *   ....ooooooo##oo###-o------ooooBB
 *   ....ooooooo#ooo----BB...........
 *   ....oooooo---------o............
 *   ....oooooo---------B............
 *   ....oooooo------oo-o.....-......
 *   ....oooooo----oo---oBB-o--oooooo
 *   ....oooooo--------BBBBBBBBBBBBBB
 *   ....-ooooo---oooo-B-.-.-......-.
 *   .....-oooooooooooBo.............
 *   .......-oo###oo--...............
 *   .........--.....................
 *   ................................
 *   ................................
 *
 * ICN# icon (1 bit):
 *   ................................
 *   ................................
 *   ................................
 *   .........###....................
 *   ........######..................
 *   ......##########................
 *   ...#####..##.######.............
 *   ######.#####...######...........
 *   ####...######...#.######........
 *   #......#..##..#...#.#######.....
 *   .......#.###.....#.....#######..
 *   .......##.##......#.#.....######
 *   .....##.....#######..#.#.....###
 *   ....#..............#....#.#.....
 *   ....#..............#.......#.#..
 *   ....#......#####.#.#..#....#..#.
 *   ####.......#######.###.###.#..#.
 *   ####.......#######.#############
 *   ####.......#######.#############
 *   ....#......#######.#.###########
 *   ....#......##......##...........
 *   ....#..............#............
 *   ....#..............#............
 *   ....#..............#.....#......
 *   ....#...............#####.######
 *   ....###...........##############
 *   ....####..........##.#.#......#.
 *   .....###........###.............
 *   .......##########...............
 *   .........##.....................
 *   ................................
 *   ................................
 *
 * ics8:
 *   .....B-BB.......
 *   ....BBBBBBB.....
 *   ...BBBBBBBBBB...
 *   .BBB-BBBBBBo.BB.
 *   BBB..BB---BBBBBB
 *   BB.---------BBB-
 *   ...----oo-----BB
 *   ...----ooooo-..B
 *   BBB----oooooBBBB
 *   BBB----#ooooBBBB
 *   BBB----o----oBBB
 *   ...---------o...
 *   ...o--------o...
 *   ...oo-------o...
 *   ...-oo---ooo#...
 *   ....#-oo-###....
 *
 * ics# icon (1 bit, hand-drawn):
 *   .......##.......
 *   .....######.....
 *   ...###.##.###...
 *   .##....##....##.
 *   ##.....##.....##
 *   ....########....
 *   ...#........#...
 *   ...#.######.#...
 *   ...#.#....#.#...
 *   ####.#....#.####
 *   ####.######.####
 *   ...#........#...
 *   ...#....###.#...
 *   ...#........#...
 *   ...##########...
 *   ....########....
 *
 * Applied after the link like vers.r (BuildIt.emu, Makefile.68k), followed by
 * SetFile -a B: without the bundle bit the Finder never reads the BNDL.
 * An install that showed the old icon keeps it until its desktop is rebuilt.
 */

#include "Types.r"

data 'icl8' (128) {
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 00F8 CED5 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 A4CE CECE CE80 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 80CE EFAB CECF CFCE CEA4"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0055 AACE CE80 0000 CEAA 0055 ABEF"
	$"CEAA F800 0000 0000 0000 0000 0000 0000"
	$"55AA CECE CE56 00F5 2A55 CEAA 0000 002B"
	$"A4F0 CECE 8000 0000 0000 0000 0000 0000"
	$"CECE 802B 0000 0079 2B55 CEAA 4F00 0000"
	$"2A00 56CF CECE A4F7 0000 0000 0000 0000"
	$"2B00 0000 0000 0079 0000 CEAA 0000 2B00"
	$"0000 4F00 2B80 EFCE CE80 2B00 0000 0000"
	$"0000 0000 0000 0079 002B CEAA 0000 0000"
	$"004F 0000 0000 0055 AAEF CECE 80F7 0000"
	$"0000 0000 0000 0079 2A55 AAAA 0000 0000"
	$"0000 2A00 4F00 0000 0000 55AA EFCE CEA4"
	$"0000 0000 00F6 F6F7 2BF6 F6F6 2B2B 2B2B"
	$"F6F6 F600 002A 004F 0000 0000 0055 A4CE"
	$"0000 0000 F956 5656 56F7 2B2B 2B2B 2BF7"
	$"F756 56F8 0000 0000 2A00 5500 0000 0000"
	$"0000 0000 F956 5656 56F7 56FA F9F9 F9F8"
	$"2BFA 56F9 0000 0000 0000 002A 0055 0000"
	$"0000 0000 F956 5656 56F7 F981 8181 8181"
	$"FA81 F8AB 0000 5500 0000 0079 0000 5500"
	$"CFCF CFAB 5656 5656 F9F8 F9FB FBFB FBFB"
	$"81FB F8AB 2B2B 79F6 F6F6 00F6 0000 5500"
	$"D0D0 F2D0 5656 5656 F9F8 F9FC FBFB FBFB"
	$"81FB F8F2 F2D6 F2F2 D6F2 F2D6 F2F2 F2F2"
	$"8081 A5A5 F9F9 F9F9 F956 F9FC FCFB FBFB"
	$"FBFB F8F2 D6D6 D6D6 D6D6 D6D6 F2F2 D6F2"
	$"0000 0000 F9F9 F9F9 F956 F9AC FCFB FBFC"
	$"FCFC F881 2B2B F7F7 F8F8 5656 F9F9 8080"
	$"0000 0000 F9F9 F9F9 F9F9 FAFD FBFA F9F8"
	$"2BF6 F880 4F00 0000 0000 0000 0000 0000"
	$"0000 0000 F9F9 F9F9 F9F9 2BF6 F6F6 2B2B"
	$"2BF7 F8FA 0000 0000 0000 0000 0000 0000"
	$"0000 0000 F9F9 F9F9 F9F9 F7F7 F7F8 F7F8"
	$"F7F8 F880 0000 0000 0000 0000 0000 0000"
	$"0000 0000 F9F9 F9F9 F9F9 F7F8 F8F8 F8F7"
	$"5656 F781 0000 0000 002B 0000 0000 0000"
	$"0000 0000 81FA F9F9 F9F9 F7F7 F8F7 5656"
	$"F82B 2BFA 7AAB F856 F8F8 5656 5656 5656"
	$"0000 0000 81FB 81F9 F9F9 F7F8 F7F7 F7F7"
	$"F8F8 ABF2 F2D6 D6D6 D6D6 D6D6 D6D6 D6D6"
	$"0000 0000 F781 FB81 FA56 F8F8 F856 5656"
	$"56F7 AB2B 002B 002B 0000 0000 0000 2B00"
	$"0000 0000 00F8 FBFB FA56 5656 5656 F9FA"
	$"81AB 8100 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 00F8 FB81 FCAC ACFB FAF8"
	$"2B00 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 00F7 2B00 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0000 0000"
};

data 'ICN#' (128) {     /* 32x32 1-bit icon, then its mask */
	$"0000 0000 0000 0000 0000 0000 0070 0000"
	$"00FC 0000 03FF 0000 1F37 E000 FDF1 F800"
	$"F1F8 BF00 8132 2FE0 0170 41FC 01B0 283F"
	$"060F E507 0800 10A0 0800 1014 081F 5212"
	$"F01F DDD2 F01F DFFF F01F DFFF 081F D7FF"
	$"0818 1800 0800 1000 0800 1000 0800 1040"
	$"0800 0FBF 0E00 3FFF 0F00 3502 0700 E000"
	$"01FF 8000 0060 0000 0000 0000 0000 0000"
	$"0000 0000 0000 0000 0000 0000 0070 0000"
	$"00FC 0000 03FF 0000 1F37 E000 FDF1 F800"
	$"F1F8 BF00 8132 2FE0 0170 41FC 01F0 283F"
	$"07FF E507 0FFF F0A0 0FFF F014 0FFF F212"
	$"FFFF FFD2 FFFF FFFF FFFF FFFF 0FFF FFFF"
	$"0FFF F800 0FFF F000 0FFF F000 0FFF F040"
	$"0FFF FFFF 0FFF FFFF 0FFF F502 07FF E000"
	$"01FF 8000 0060 0000 0000 0000 0000 0000"
};

data 'ics8' (128) {
	$"0000 0000 0055 F7D5 D500 0000 0000 0000"
	$"0000 0000 80CE CEA4 D5D5 D500 0000 0000"
	$"0000 00AA CECE EFCE CE80 D5D5 D500 0000"
	$"0055 CECE 2BCE CED5 80CE CE56 00D5 D500"
	$"AACE 8000 00CE A400 00F6 80A3 CE55 D5D5"
	$"CE55 002B 2B2B F6F6 F6F6 F6F6 AACE AA2B"
	$"0000 00F7 F7F7 2BF9 56F8 F7F8 F7F7 CECE"
	$"0000 00F8 F7F7 F7FA FAFA F9F9 F800 0055"
	$"CECE AAF7 F7F8 F7FB 81FA F9F9 80CE CECE"
	$"AAAA AAF7 F8F8 F7FC 81FA FAF9 80AA AAAA"
	$"D5D5 D5F8 F8F8 F756 F72B F6F6 56D5 D5D5"
	$"0000 00F8 F8F8 F72B 2B2B 2B2B 5600 0000"
	$"0000 0056 F8F8 F72B F7F7 F82B 5600 0000"
	$"0000 00F9 F9F8 F72B 2B2B 2BF8 5600 0000"
	$"0000 00F6 F9F9 F7F7 F8F9 FAFA FC00 0000"
	$"0000 0000 FCF6 5656 F7FC FCFC 0000 0000"
};

data 'ics#' (128) {     /* 16x16 1-bit icon, then its mask */
	$"0180 07E0 1DB8 6186 C183 0FF0 1008 17E8"
	$"1428 F42F F7EF 1008 10E8 1008 1FF8 0FF0"
	$"0780 0FE0 1FF8 7FF6 E7FF DFFF 1FFF 1FF9"
	$"FFFF FFFF FFFF 1FF8 1FF8 1FF8 1FF8 0FF0"
};

resource 'FREF' (128) {
    'APPL', 0, ""
};

resource 'BNDL' (128) {
    'ABrg', 0,
    {
        'ICN#', { 0, 128 },
        'FREF', { 0, 128 }
    }
};

/* Owner ("signature") resource: type = the creator, ID 0. */
data 'ABrg' (0, "Owner resource") {
    $"00"
};
