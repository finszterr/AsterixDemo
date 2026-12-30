"""Source of the exe patch `online_race` (see exe_patch.py): assembles it into net_code.py.

usage:  py net_asm.py          (needs `py -m pip install keystone-engine`; only to change the code)

Up to four people in one race, each on their own computer. Every computer runs the whole race;
only the controls travel (lockstep). One frame of the race is always 30 ms, and frame number k is
computed from the controls of all players for frame k, which play_online.pyw puts into RING. As
the race code works with whole numbers and one random number generator, all computers get the same
race. What only belongs to the picture (camera, display, menus) follows the player of this
computer and gets its own random numbers.

play_online.pyw talks to the game through the block at NET (layout below, 32-bit words unless
noted): it fills N..TRACK and sets CMD to 1; the main menu then starts the race by itself. Without
that nothing here changes the game.
"""
import os

ORG = 0x48c300            # unused end of the .rsrc section
END = 0x48d000
NET = 0x4a2000            # zero memory behind the .reloc section (its size in memory is raised)

FIELDS = """
CMD N LOCAL CHARS SEED TRACK
ON HEAD TICK PHASE
OUT_HEADING OUT_MAG OUT_COUNT OUT_SEQ
SIMSEED LOCALSEED VIEW LIVE FRAME ESC FPCW
""".split()
# CMD         1: start a race from the main menu (the game sets it back to 0)
# N, LOCAL    number of people, and which of them sits here (0..3)
# CHARS       4 bytes: figure of car 0..3, all different
# ON          1 from the start until the race is left
# HEAD, TICK  frames in RING / frames computed
# PHASE       1 main menu, 2 race loaded, 3 racing, 4 race over
# OUT_*       controls of this player: direction (0..65535), strength, and for each of the four
#             buttons a byte that counts how often it was pressed
FIELD = {name: NET + 4 * i for i, name in enumerate(FIELDS)}
PADCFG = NET + 0x100      # copy of the player's key assignment, reads from pad 0
PADBUF = NET + 0x180
HASHES = NET + 0x400      # check value of frame k at [k % 256]
RING = NET + 0x1000       # 256 frames of 4 x (u16 direction, u16 strength, u8 buttons, u8 gone, u16 0)
SIZE = 0x3000
FRAME_TIME = 0xc00        # 102400 / 3072 = 33.3 frames a second, the game's own limit
INTRO = 100               # frames until the countdown starts

ENTRIES = """init frame leave menu title pace begin pad steer pace_ai vis hit go pause results cam cam_end
hud icons rumble near near_cam near_one local""".split()

SOURCE = """
n_init:                             # race set-up (function table)
    cmp dword ptr [ON], 0
    je 0x413860
    mov eax, dword ptr [0x46c734]
    mov dword ptr [LOCALSEED], eax
    mov eax, dword ptr [SEED]
    mov dword ptr [0x46c734], eax
    call 0x413860
    push eax
    push esi
    push edi
    mov eax, dword ptr [0x46c734]
    mov dword ptr [SIMSEED], eax
    mov eax, dword ptr [LOCALSEED]
    mov dword ptr [0x46c734], eax
    mov eax, dword ptr [N]
    mov byte ptr [0x480e54], al
    xor ecx, ecx
    mov edx, dword ptr [0x46f80c]
init_car:
    mov byte ptr [edx+9], 0         # driven by a person
    add edx, 0x1f8
    inc ecx
    cmp ecx, eax
    jl init_car
    imul eax, dword ptr [LOCAL], 0x1f8
    mov dword ptr [VIEW], eax
    xor eax, eax
    mov dword ptr [TICK], eax
    mov dword ptr [LIVE], eax
    mov dword ptr [ESC], eax
    mov edi, OUT_HEADING
    mov ecx, 4
    rep stosd
    mov edi, PADBUF
    mov ecx, 8
    rep stosd
    mov esi, dword ptr [0x46f80c]
    add esi, 12                     # key assignment of car 0: pad 0
    mov edi, PADCFG
    mov ecx, 20
    rep movsd dword ptr es:[edi], dword ptr [esi]
    mov edx, dword ptr [0x46f80c]   # its pointers go to PADBUF
    add edx, 0x5c
    mov ecx, 4
init_ptr:
    mov eax, dword ptr [PADCFG+0x2c+ecx*4]
    test eax, eax
    je init_ptr_next
    sub eax, edx
    add eax, PADBUF
    mov dword ptr [PADCFG+0x2c+ecx*4], eax
init_ptr_next:
    loop init_ptr
    mov eax, dword ptr [LOCAL]
    movzx ecx, byte ptr [0x480e88+eax]
    push -1                         # portrait of the player here, as with one player
    push 0
    push -1
    push -1
    push -1
    push ecx
    call 0x42eb00
    add esp, 24
    mov byte ptr [0x4815a0], 1
    mov byte ptr [0x47def4], 0      # do not wait for a key after loading
    mov byte ptr [0x46fa65], 0
    mov dword ptr [PHASE], 2
    pop edi
    pop esi
    pop eax
    ret

n_frame:                            # one race frame (function table)
    cmp dword ptr [ON], 0
    jne frame_on
    cmp dword ptr [CMD], 1          # leave the demo race when a start is waiting
    jne 0x414770
    mov eax, dword ptr [0x46fa8c]
    cmp dword ptr [eax+0x894], 0
    jne 0x414770
    mov byte ptr [eax+0x8e7], 1
    mov eax, 3
    ret
frame_on:
    cmp dword ptr [0x481218], 4
    jl frame_live
    mov dword ptr [PHASE], 4
    jmp 0x414770
frame_live:
    mov eax, dword ptr [TICK]
    cmp eax, dword ptr [HEAD]
    jb frame_go
    push 1                          # nothing arrived yet: back to the message loop
    call dword ptr [0x46009c]
    mov eax, 1
    ret
frame_go:
    mov dword ptr [PHASE], 3
    mov dword ptr [LIVE], 1
    mov eax, dword ptr [0x46c734]
    mov dword ptr [LOCALSEED], eax
    mov eax, dword ptr [SIMSEED]
    mov dword ptr [0x46c734], eax
    mov dword ptr [FPCW], 0x27f     # the same rounding everywhere
    fldcw word ptr [FPCW]
    call 0x414770
    mov dword ptr [LIVE], 0
    ret

n_leave:                            # end of the race (function table)
    cmp dword ptr [ON], 0
    je 0x417020
    mov byte ptr [0x480e54], 1
    call 0x417020
    mov ecx, dword ptr [0x46fa8c]
    mov byte ptr [ecx+0x8e7], 1     # back to the main menu
    mov dword ptr [ON], 0
    mov dword ptr [LIVE], 0
    mov dword ptr [VIEW], 0
    mov dword ptr [PHASE], 0
    ret

n_title:                            # frame of the title screen (state table)
    cmp dword ptr [CMD], 1
    jne 0x4355e0
    mov dword ptr [0x47b150], 4     # as if start had been pressed
    mov dword ptr [0x47ad88], 0
    jmp 0x4355e0

n_menu:                             # frame of the main menu (state table)
    mov dword ptr [PHASE], 1
    cmp dword ptr [CMD], 1
    jne 0x4374a0
    cmp dword ptr [0x47ab64], 0
    je 0x4374a0
    push ebx
    push esi
    push edi
    mov dword ptr [CMD], 0
    mov dword ptr [ON], 1
    mov eax, dword ptr [TRACK]
    mov dword ptr [0x45fc2c], eax
    lea ecx, [eax+0x30]             # data/catap1.. or data/catapu
    test eax, eax
    jne menu_digit
    mov cl, 0x75
menu_digit:
    mov byte ptr [0x463c62], cl
    mov byte ptr [0x463c4e], cl
    mov byte ptr [0x463d6e], cl
    mov ebx, dword ptr [0x46fa8c]
    mov dword ptr [ebx+0x8a4], 6    # catapult race
    mov dword ptr [ebx+0x8dc], 1
    mov dword ptr [ebx+0x8e0], 0
    mov dword ptr [ebx+0x894], 0
    mov byte ptr [ebx+0x8e6], 0
    mov byte ptr [ebx+0x8e7], 0
    call 0x43a100                   # leaves the menu like the demo does
    mov ebx, dword ptr [0x46fa8c]
    mov dword ptr [ebx+0x894], 1
    xor ecx, ecx
menu_figure:
    movzx eax, byte ptr [CHARS+ecx]
    mov dword ptr [ebx+0x884+ecx*4], eax
    inc ecx
    cmp ecx, 4
    jl menu_figure
    pop edi
    pop esi
    pop ebx
    mov eax, 3
    ret

n_pace:                             # frame time; the race follows the frames in RING instead
    cmp dword ptr [ON], 0
    je 0x41f750
    cmp dword ptr [0x481218], 4
    jge 0x41f750
    mov eax, FRAME_TIME
    ret

n_begin:                            # start of the controls (instead of the pad update 0x41fce0)
    push dword ptr [esp+4]
    call 0x41fce0
    pop ecx
    cmp dword ptr [LIVE], 0
    je begin_end
    pushad
    push PADBUF
    push PADCFG
    call 0x420120
    add esp, 8
    mov ecx, 3                      # buttons
begin_button:
    cmp byte ptr [PADBUF+4+ecx], 0
    je begin_button_next
    cmp byte ptr [PADBUF+20+ecx], 0
    jne begin_button_next
    inc byte ptr [OUT_COUNT+ecx]
begin_button_next:
    dec ecx
    jns begin_button
    movzx esi, byte ptr [PADBUF]    # forward
    movzx edi, byte ptr [PADBUF+3]  # right - left
    movzx eax, byte ptr [PADBUF+2]
    sub edi, eax
    xor ebx, ebx
    cmp esi, 0x32
    jg begin_dir
    lea eax, [edi+0x32]
    cmp eax, 0x64
    jbe begin_out
begin_dir:                          # turned by the camera: a direction on the ground
    mov edx, dword ptr [0x481620]
    mov edx, dword ptr [edx+0x14]
    movsx eax, word ptr [edx+0x34]
    imul eax, esi
    movsx ecx, word ptr [edx+0x30]
    imul ecx, edi
    add eax, ecx
    sar eax, 12
    movsx ecx, word ptr [edx+0x40]
    imul ecx, esi
    movsx edx, word ptr [edx+0x3c]
    imul edx, edi
    add ecx, edx
    sar ecx, 12
    mov esi, eax
    mov edi, ecx
    imul eax, eax
    imul ecx, ecx
    add eax, ecx
    push eax
    fild dword ptr [esp]
    pop eax
    fsqrt
    call 0x453b0c
    lea ebx, [eax+1]
    mov eax, edi
    shl eax, 14
    cdq
    idiv ebx
    neg eax
    push eax
    mov eax, esi
    shl eax, 14
    cdq
    idiv ebx
    neg eax
    push eax
    call 0x43fe60
    add esp, 8
    movzx eax, ax
    mov dword ptr [OUT_HEADING], eax
begin_out:
    mov dword ptr [OUT_MAG], ebx
    inc dword ptr [OUT_SEQ]
    mov eax, dword ptr [TICK]
    inc dword ptr [TICK]
    and eax, 255
    shl eax, 5
    add eax, RING
    mov dword ptr [FRAME], eax
    popad
begin_end:
    ret

n_pad:                              # controls of car n (instead of 0x420120(keys, state))
    cmp dword ptr [LIVE], 0
    je 0x420120
    push ebx
    mov ebx, dword ptr [esp+0x20]   # n: [esp+0x10] of the caller
    mov edx, dword ptr [FRAME]
    mov bl, byte ptr [edx+ebx*8+4]
    mov edx, dword ptr [esp+12]     # state
    mov ecx, 4
pad_button:
    shr bl, 1
    sbb al, al
    mov byte ptr [edx+ecx], al
    mov byte ptr [edx+ecx+16], 0
    inc ecx
    cmp ecx, 8
    jl pad_button
    pop ebx
    ret

n_steer:                            # jumped to at 0x4154e9; esi = car offset, eax = first car
    cmp dword ptr [LIVE], 0
    jne steer_net
    movzx cx, byte ptr [esi+eax+0x5c]
    jmp 0x4154ef
steer_net:
    mov ecx, dword ptr [esp+0x10]
    mov edx, dword ptr [FRAME]
    lea ecx, [edx+ecx*8]
    cmp byte ptr [ecx+5], 0         # gone: the computer drives
    jne 0x4157a3
    movzx ebx, word ptr [ecx+2]
    movsx ecx, word ptr [ecx]
    mov edx, dword ptr [esi+eax+4]
    mov ebp, dword ptr [edx+0x80]
    mov ebp, dword ptr [ebp+0x14]
    mov dword ptr [esp+0x18], ebp
    test ebx, ebx
    je 0x41564d
    mov eax, ecx
    jmp 0x4155d1

n_pace_ai:                          # reference distance of the computer drivers (0x41d400)
    cmp dword ptr [ON], 0
    je 0x41d400
    pushad
    mov eax, dword ptr [0x47df14]
    test eax, eax
    jle ai_time
    sub eax, dword ptr [0x47deb0]
    mov dword ptr [0x47df14], eax
ai_time:
    xor eax, eax                    # average of the people still there
    xor ebx, ebx
    xor ecx, ecx
    mov esi, dword ptr [0x46f80c]
    mov edi, dword ptr [FRAME]
ai_sum:
    cmp byte ptr [edi+ecx*8+5], 0
    jne ai_sum_next
    add eax, dword ptr [esi+0x19c]
    inc ebx
ai_sum_next:
    add esi, 0x1f8
    inc ecx
    cmp ecx, dword ptr [N]
    jl ai_sum
    test ebx, ebx
    je ai_drive
    cdq
    idiv ebx
    mov dword ptr [0x47df10], eax
ai_drive:
    cmp dword ptr [LIVE], 0
    je ai_end
    xor ebx, ebx                    # cars of people who left
    mov esi, dword ptr [0x46f80c]
ai_car:
    cmp byte ptr [edi+ebx*8+5], 0
    je ai_car_next
    cmp byte ptr [esi+8], 0
    je ai_car_next
    mov byte ptr [esi+9], 1         # turns like a computer driver
    push esi
    call 0x41d440
    pop ecx
ai_car_next:
    add esi, 0x1f8
    inc ebx
    cmp ebx, dword ptr [N]
    jl ai_car
ai_end:
    popad
    ret

n_vis:                              # al = bit of the view; esi = object outside of the picture
    mov al, byte ptr [0x47d354]
    cmp dword ptr [ON], 0
    je vis_end
    or byte ptr [esi+0x5a], al      # effects may not depend on who looks
    xor al, al
vis_end:
    ret

n_hit:                              # does the sound of the last hit still play?
    cmp dword ptr [LIVE], 0
    je 0x4402e0
    xor eax, eax
    test byte ptr [TICK], 7
    setne al
    ret

n_go:                               # cross pressed at the portrait?
    cmp dword ptr [ON], 0
    je 0x433de0
    cmp dword ptr [TICK], INTRO
    jb go_no
    push -1
    push -1
    movzx eax, word ptr [0x480e62]
    push eax
    movzx eax, word ptr [0x480e60]
    push eax
    call 0x42ecf0
    add esp, 16
    mov dword ptr [0x481218], 1
    call 0x417010
go_no:
    xor eax, eax
    ret

n_pause:                            # pause menu: not while the others drive
    cmp dword ptr [LIVE], 0
    je 0x42c290
    mov eax, dword ptr [0x46fa8c]
    movzx eax, word ptr [eax+0x208]
    push eax
    call 0x44f4a0
    pop ecx
    mov eax, 1
    cmp byte ptr [0x472199], 0      # Esc for two seconds: leave the race
    jne pause_esc
    mov dword ptr [ESC], 0
    ret
pause_esc:
    inc dword ptr [ESC]
    cmp dword ptr [ESC], 66
    jl pause_end
    mov eax, 3
pause_end:
    ret

n_results:                          # results: figures of all four from the race
    cmp dword ptr [ON], 0
    je 0x417120
    mov byte ptr [0x480e54], 0
    call 0x417120
    jmp all_cars

own_car:                            # the picture is made for car 0 of one player
    mov eax, dword ptr [VIEW]
    add dword ptr [0x46f80c], eax
    mov byte ptr [0x480e54], 1
    ret
all_cars:
    push eax
    mov eax, dword ptr [N]
    mov byte ptr [0x480e54], al
    pop eax
    ret
cars_back:
    push eax
    mov eax, dword ptr [VIEW]
    sub dword ptr [0x46f80c], eax
    pop eax
    jmp all_cars

n_cam:
    cmp dword ptr [ON], 0
    je 0x4150e0
    call own_car
    call 0x4150e0
    jmp cars_back

n_cam_end:
    cmp dword ptr [ON], 0
    je 0x414d80
    call own_car
    call 0x414d80
    jmp cars_back

n_hud:
    cmp dword ptr [ON], 0
    je 0x416580
    call own_car
    call 0x416580
    jmp cars_back

n_icons:                            # the four figures at the side: all cars
    cmp dword ptr [ON], 0
    je 0x416ee0
    call cars_back
    call 0x416ee0
    jmp own_car

n_rumble:                           # cl = number of pads that may rumble
    mov cl, byte ptr [0x480e54]
    cmp dword ptr [ON], 0
    je rumble_end
    xor cl, cl
rumble_end:
    ret

n_near:                             # who is close behind: only for the player here; jump at 0x41629d
    cmp dword ptr [ON], 0
    jne near_on
    mov al, byte ptr [0x480e54]
    mov byte ptr [esp+0x14], 0
    test al, al
    jmp 0x4162a9
near_on:
    mov eax, dword ptr [LOCAL]
    mov byte ptr [esp+0x14], al
    or al, 1
    jmp 0x4162a9
n_near_cam:                         # edx = number of the car * 16 -> its camera
    cmp dword ptr [ON], 0
    je near_cam_get
    xor edx, edx
near_cam_get:
    mov edx, dword ptr [edx+0x481620]
    ret
n_near_one:                         # al = number of pictures
    mov al, byte ptr [0x480e54]
    cmp dword ptr [ON], 0
    je near_one_end
    mov al, 1
near_one_end:
    ret

n_local:                            # the race is computed, the picture follows (0x4258a0)
    cmp dword ptr [LIVE], 0
    je 0x4258a0
    pushad
    mov eax, dword ptr [0x46c734]
    mov dword ptr [SIMSEED], eax
    mov ecx, dword ptr [LOCALSEED]
    mov dword ptr [0x46c734], ecx
    mov edi, 4                      # check value of the frame
    mov esi, dword ptr [0x46f80c]
local_car:
    mov ebx, dword ptr [esi]
    mov ecx, dword ptr [ebx]
    mov ecx, dword ptr [ecx+0x14]
    mov edx, 2
local_pos:
    rol eax, 5
    xor eax, dword ptr [ecx+0x10+edx*4]
    imul eax, eax, 0x1000193
    dec edx
    jns local_pos
    rol eax, 5
    xor eax, dword ptr [ecx+0x56]
    imul eax, eax, 0x1000193
    rol eax, 5
    xor eax, dword ptr [esi+0x19c]
    imul eax, eax, 0x1000193
    add esi, 0x1f8
    dec edi
    jne local_car
    mov ecx, dword ptr [TICK]
    dec ecx
    and ecx, 255
    mov dword ptr [HASHES+ecx*4], eax
    popad
    jmp 0x4258a0
"""


def main():
    import re

    import keystone
    ks = keystone.Ks(keystone.KS_ARCH_X86, keystone.KS_MODE_32)
    names = dict(FIELD, PADCFG=PADCFG, PADBUF=PADBUF, HASHES=HASHES, RING=RING, INTRO=INTRO,
                 FRAME_TIME=FRAME_TIME)
    # a table in front: the addresses of the entry points are read back from it
    table = ''.join(f'jmp n_{e}\n' for e in ENTRIES)
    text = '\n'.join(ln.split('#')[0].rstrip() for ln in (table + SOURCE).splitlines())
    text = re.sub(r'\b[A-Z][A-Z_]*\b', lambda m: hex(names[m[0]]) if m[0] in names else m[0], text)
    text = '\n'.join(ln for ln in text.splitlines() if ln.strip())
    code = bytes(ks.asm(text, ORG)[0])
    entry, o = {}, 0
    for e in ENTRIES:
        n = 2 if code[o] == 0xeb else 5
        entry[e] = ORG + o + n + int.from_bytes(code[o + 1:o + n], 'little', signed=True)
        o += n
    if ORG + len(code) > END:
        raise SystemExit(f'{len(code)} bytes: too long')
    assert all(ORG + o <= v < ORG + len(code) for v in entry.values()), entry
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, 'net_code.py'), 'w', newline='\n') as f:
        f.write('"""Machine code of the patch `online_race`, made by net_asm.py - do not edit."""\n')
        f.write(f'ORG = {ORG:#x}\nENTRY = {{\n')
        f.write(''.join(f"    '{k}': {v:#x},\n" for k, v in entry.items()) + '}\nCODE = bytes.fromhex(\n')
        h = code.hex()
        f.write('\n'.join(f"    '{h[i:i + 100]}'" for i in range(0, len(h), 100)) + ')\n')
    print(f'{len(code)} bytes, room for {END - ORG}')


if __name__ == '__main__':
    main()
