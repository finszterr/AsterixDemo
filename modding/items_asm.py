"""Source of the exe patch `track_items` (see exe_patch.py): assembles it into items_code.py.

usage:  py items_asm.py          (needs `py -m pip install keystone-engine`; only to change the code)

The routines run on custom tracks whose bana.sfp holds the nodes they look for by name:
  GFX_ITEMA0-7   bejgli:        15 s of scatter shots, every throw sends four walnuts along
  GFX_ITEMB0-7   star:          15 s of power shots, 1.75 times as fast
  GFX_ITEMC0-7   surprise gift: speed, shield, scatter shots, power shots, a high hop for the
                                driver (bad luck), or a pirouette for all the others
  GFX_SLEIGH     flies circles of SLEIGH_R around its place and drops bags and potions
  GFX_SNOW0-3    snowfall around player 1, 4-7 around player 2 (8192 x 8192 tiles that repeat
                 every 1024 units in height)
A collected item spins above its catapult while it works and is back in its place COOL later.
"""
import os

import net_asm

ORG = 0x4a1250            # unused end of the .reloc section, see _track_items_patch
DATA = 0x4a1c00           # variables, up to 0x4a2000
END = 0x4a1980            # exe_patch.py keeps the food menu from here up to DATA
SECOND = 102400
ITEM_TIME, GIFT_TIME, COOL = 15 * SECOND, 2 * SECOND, 6 * SECOND
SLEIGH_R, DROP_TIME = 9000, 15 * SECOND
WALNUTS = 16

SOURCE = f"""
.set ITEMS, {DATA}
.set NET_VIEW, {net_asm.FIELD['VIEW']}
.set NET_ON, {net_asm.FIELD['ON']}
.set ITEMS_END, {DATA + 0x2a0}
.set NUTS, {DATA + 0x2a0}
.set SCATTER, {DATA + 0x2e0}
.set POWER, {DATA + 0x2f0}
.set CLOCK, {DATA + 0x300}
.set SNOW, {DATA + 0x310}
.set SLEIGH, {DATA + 0x330}
.set DROP, {DATA + 0x340}
.set NAME, {DATA + 0x348}
.set POS, {DATA + 0x360}
.set VEL, {DATA + 0x370}
.set TMP, {DATA + 0x380}

reset:                              # instead of the scatter call at every race start
    call 0x417800
    pushad
    mov edi, ITEMS
    mov ecx, 256
    xor eax, eax
    rep stosd
    cmp dword ptr [0x45fc2c], 0
    je reset_end
    mov dword ptr [NAME], 0x5f584647        # GFX_
    mov dword ptr [NAME+4], 0x4d455449      # ITEM
    mov edi, ITEMS
    xor ebx, ebx
find_item:                          # ebx = kind * 8 + number
    mov eax, ebx
    mov ecx, ebx
    shr eax, 3
    and ecx, 7
    mov dword ptr [edi+24], eax
    add eax, 0x41
    add ecx, 0x30
    mov byte ptr [NAME+8], al
    mov byte ptr [NAME+9], cl
    call lookup
    mov dword ptr [edi], eax
    test eax, eax
    je next_find
    call place
    mov ecx, dword ptr [eax]
    mov dword ptr [edi+4], ecx
    mov ecx, dword ptr [eax+4]
    mov dword ptr [edi+8], ecx
    mov ecx, dword ptr [eax+8]
    mov dword ptr [edi+12], ecx
    mov dword ptr [edi+16], -1
next_find:
    add edi, 28
    inc ebx
    cmp ebx, 24
    jl find_item
    mov dword ptr [NAME+4], 0x574f4e53      # SNOW
    mov byte ptr [NAME+9], 0
    xor ebx, ebx
find_snow:
    lea eax, [ebx+0x30]
    mov byte ptr [NAME+8], al
    call lookup
    mov dword ptr [SNOW+ebx*4], eax
    inc ebx
    cmp ebx, 8
    jl find_snow
    mov dword ptr [NAME+4], 0x49454c53      # SLEI
    mov dword ptr [NAME+8], 0x00004847      # GH
    call lookup
    test eax, eax
    je reset_end
    mov edi, SLEIGH
    mov dword ptr [edi], eax
    call place
    mov ecx, dword ptr [eax]
    mov dword ptr [edi+4], ecx
    mov ecx, dword ptr [eax+4]
    mov dword ptr [edi+8], ecx
    mov ecx, dword ptr [eax+8]
    mov dword ptr [edi+12], ecx
    mov dword ptr [DROP], {DROP_TIME}
reset_end:
    popad
    ret

lookup:                             # node called NAME or 0
    push NAME
    call 0x428eb0
    pop ecx
    ret

place:                              # eax = node -> address of its x, y, z
    test byte ptr [eax], 0x80
    jne place_end
    mov eax, dword ptr [eax+0x14]
place_end:
    add eax, 0x10
    ret

carpos:                             # ebx = car -> eax = address of the catapult's x, y, z
    mov eax, dword ptr [ebx]
    mov eax, dword ptr [eax]
    mov eax, dword ptr [eax+0x14]
    add eax, 0x10
    ret

moveto:                             # edi -> node; eax, ecx, edx = x, y, z; ebp = yaw
    push 2
    push 0
    push ebp
    push 0
    push dword ptr [edi]
    push 2
    push edx
    push ecx
    push eax
    push dword ptr [edi]
    call 0x428980
    add esp, 20
    call 0x428bb0
    add esp, 20
    ret

update:                             # every frame of the race, before the pickups move
    pushad
    cmp dword ptr [0x45fc2c], 0
    je update_end
    mov esi, dword ptr [0x47deb0]           # esi = frame time
    add dword ptr [CLOCK], esi
    xor ecx, ecx
timers:                             # scatter and power shots run out
    mov eax, dword ptr [SCATTER+ecx*4]
    sub eax, esi
    jns timer_set
    xor eax, eax
timer_set:
    mov dword ptr [SCATTER+ecx*4], eax
    inc ecx
    cmp ecx, 8
    jl timers

    mov edi, ITEMS
item:
    mov eax, dword ptr [edi]
    test eax, eax
    je next_item
    mov ebp, dword ptr [CLOCK]
    sar ebp, 2
    cmp dword ptr [edi+20], 0
    jle waiting
    sub dword ptr [edi+20], esi
    jg away
    mov dword ptr [edi+16], -1              # back in its place
    mov byte ptr [eax+1], 1
    jmp home
away:
    mov ebx, dword ptr [edi+16]
    test ebx, ebx
    js next_item
    cmp dword ptr [edi+20], {COOL}
    jg above
    mov dword ptr [edi+16], -1              # used up: hidden for a while
    mov byte ptr [eax+1], 0
    jmp next_item
above:
    imul ebx, ebx, 0x1f8
    add ebx, dword ptr [0x46f80c]
    call carpos
    mov ecx, dword ptr [eax+4]
    mov edx, dword ptr [eax+8]
    mov eax, dword ptr [eax]
    sub ecx, 1500
    call moveto
    jmp next_item
home:
    mov eax, dword ptr [edi+4]
    mov ecx, dword ptr [edi+8]
    mov edx, dword ptr [edi+12]
    call moveto
    jmp next_item
waiting:
    xor ecx, ecx
    mov ebx, dword ptr [0x46f80c]
who:                                # does a catapult touch it?
    call carpos
    mov edx, dword ptr [eax]
    sub edx, dword ptr [edi+4]
    add edx, 750
    cmp edx, 1500
    ja not_this
    mov edx, dword ptr [eax+8]
    sub edx, dword ptr [edi+12]
    add edx, 750
    cmp edx, 1500
    ja not_this
    mov eax, dword ptr [ebx]
    cmp dword ptr [eax+0xd8], -900          # jumps over it
    jl not_this
    mov dword ptr [edi+16], ecx
    call collect
    jmp next_item
not_this:
    add ebx, 0x1f8
    inc ecx
    cmp ecx, 4
    jl who
    jmp home
next_item:
    add edi, 28
    cmp edi, ITEMS_END
    jl item

    xor ecx, ecx                    # walnuts vanish where they come to rest
nut:
    mov eax, dword ptr [NUTS+ecx*4]
    test eax, eax
    je next_nut
    cmp dword ptr [eax+4], 0
    jne next_nut
    mov dword ptr [eax+4], 3
    mov byte ptr [eax+0x5e], 0
    mov dword ptr [eax+0x7c], 0
    mov edx, dword ptr [eax+0x48]
    mov byte ptr [edx+1], 0
    mov edx, dword ptr [eax+0x4c]
    mov byte ptr [edx+1], 0
    mov edx, dword ptr [eax+0x50]
    mov byte ptr [edx+1], 0
next_nut:
    inc ecx
    cmp ecx, {WALNUTS}
    jl nut

    mov edi, SLEIGH
    cmp dword ptr [edi], 0
    je snowfall
    imul eax, dword ptr [CLOCK], 1165       # 65536 = one round, 36 s
    shr eax, 16
    mov dword ptr [TMP], eax
    mov ebp, eax
    neg ebp
    fild dword ptr [TMP]
    fmul qword ptr [0x460238]
    fsincos                         # st0 = cos, st1 = sin
    mov dword ptr [TMP], {SLEIGH_R}
    fimul dword ptr [TMP]
    fistp dword ptr [POS]
    fimul dword ptr [TMP]
    fistp dword ptr [POS+8]
    mov eax, dword ptr [POS]
    add eax, dword ptr [edi+4]
    mov edx, dword ptr [POS+8]
    add edx, dword ptr [edi+12]
    mov ecx, dword ptr [edi+8]
    mov dword ptr [POS], eax
    mov dword ptr [POS+4], ecx
    mov dword ptr [POS+8], edx
    call moveto
    sub dword ptr [DROP], esi
    jg snowfall
    mov dword ptr [DROP], {DROP_TIME}
    add dword ptr [POS+4], 700
    push POS
    call 0x41b7b0
    pop ecx

snowfall:
    xor esi, esi                    # number of the node; ebx = car
    mov ebx, dword ptr [0x46f80c]
    add ebx, dword ptr [NET_VIEW]   # online: the car of the player here (0 otherwise)
flakes:
    cmp dword ptr [SNOW+esi*4], 0
    je update_end
    call carpos
    mov ecx, dword ptr [eax-0x10+0x10]
    mov edx, dword ptr [eax+8]
    push edx
    push ecx
    movsx ecx, word ptr [eax+0x24]          # 3072 units ahead of the catapult
    movsx edx, word ptr [eax+0x30]
    imul ecx, ecx, 3
    imul edx, edx, 3
    sar ecx, 2
    sar edx, 2
    pop eax
    add ecx, eax
    pop eax
    add edx, eax
    push edx
    push ecx
    call 0x45f9a0                   # height of the ground there
    pop ecx
    pop edx
    mov ebp, dword ptr [CLOCK]
    shr ebp, 6
    and ebp, 1023
    add ebp, eax                    # ebp = y
    sub ecx, 4096
    sub edx, 4096
    sar ecx, 13
    sar edx, 13
    mov eax, esi                    # tile esi & 3: + (0 or 1, 0 or 1)
    and eax, 1
    add ecx, eax
    mov eax, esi
    shr eax, 1
    and eax, 1
    add edx, eax
    shl ecx, 13
    shl edx, 13
    push 2
    push edx
    push ebp
    push ecx
    push dword ptr [SNOW+esi*4]
    call 0x428980
    add esp, 20
    inc esi
    cmp esi, 4
    jne flakes_more
    cmp dword ptr [NET_ON], 0       # online: one player per picture
    jne update_end
    add ebx, 0x1f8
    cmp byte ptr [0x480e54], 1
    jbe update_end
flakes_more:
    cmp esi, 8
    jl flakes
update_end:
    popad
    jmp 0x41b590

collect:                            # ebx = car, ecx = its number, edi = item
    pushad
    mov dword ptr [edi+20], {ITEM_TIME + COOL}
    mov eax, dword ptr [ebx]
    push 0x10000
    push 0x3e80
    push 0xfde8
    push 0x207
    push dword ptr [eax+0x18]
    call 0x4401d0
    add esp, 20
    call carpos
    mov esi, 5
sparkle:
    push eax
    push 0
    push dword ptr [eax+8]
    mov edx, dword ptr [eax+4]
    sub edx, 400
    push edx
    push dword ptr [eax]
    push 0x12
    call 0x4198e0
    add esp, 20
    pop eax
    dec esi
    jne sparkle
    mov ecx, dword ptr [edi+16]
    mov eax, dword ptr [edi+24]
    test eax, eax
    je scatter
    dec eax
    je power
    mov dword ptr [edi+20], {GIFT_TIME + COOL}
    call 0x453a9c
    xor edx, edx
    mov ecx, 6
    div ecx
    mov ecx, dword ptr [edi+16]
    mov eax, dword ptr [ebx+4]
    dec edx
    js speed
    je shield
    dec edx
    je scatter
    dec edx
    je power
    dec edx
    je hop
    xor ecx, ecx                    # all the others: a pirouette
    mov esi, dword ptr [0x46f80c]
rival:
    cmp esi, ebx
    je next_rival
    mov eax, dword ptr [esi]
    cmp byte ptr [eax+0x2c], 0
    jne next_rival
    mov dword ptr [eax+0xc4], 5000
    cmp dword ptr [eax+0xd8], 0
    jne next_rival
    mov word ptr [eax+0xf6], -2400
    mov dword ptr [eax+0xd8], -1
next_rival:
    add esi, 0x1f8
    inc ecx
    cmp ecx, 4
    jl rival
    jmp collected
hop:
    mov eax, dword ptr [ebx]
    cmp dword ptr [eax+0xd8], 0
    jne collected
    mov word ptr [eax+0xf6], -5200
    mov dword ptr [eax+0xd8], -1
    jmp collected
speed:
    mov ecx, dword ptr [0x480e84]
    mov dword ptr [eax+0x78], ecx
    jmp collected
shield:
    mov ecx, dword ptr [0x480e84]
    mov dword ptr [eax+0x7c], ecx
    jmp collected
scatter:
    mov dword ptr [SCATTER+ecx*4], {ITEM_TIME}
    jmp collected
power:
    mov dword ptr [POWER+ecx*4], {ITEM_TIME}
collected:
    popad
    ret

throw:                              # (shot, &position, &velocity), esi = car
    push ebp
    mov ebp, esp
    pushad
    mov eax, esi
    sub eax, dword ptr [0x46f80c]
    xor edx, edx
    mov ecx, 0x1f8
    div ecx
    mov ebx, eax                    # ebx = number of the car
    mov edi, dword ptr [ebp+16]
    movsx eax, word ptr [edi]               # copy of the velocity
    movsx edx, word ptr [edi+4]
    movsx ecx, word ptr [edi+2]
    cmp dword ptr [POWER+ebx*4], 0
    je plain
    imul eax, eax, 7
    sar eax, 2
    imul edx, edx, 7
    sar edx, 2
plain:
    mov dword ptr [VEL], eax
    mov dword ptr [VEL+4], edx
    mov dword ptr [VEL+8], ecx
    mov word ptr [edi], ax
    mov word ptr [edi+4], dx
    push edi
    push dword ptr [ebp+12]
    push dword ptr [ebp+8]
    call 0x419400
    add esp, 12
    cmp dword ptr [SCATTER+ebx*4], 0
    je throw_end
    mov dword ptr [TMP+4], 0
walnut:
    mov ecx, dword ptr [TMP+4]
    movsx ebx, word ptr [angles+ecx*4]      # cos, sin
    movsx ecx, word ptr [angles+ecx*4+2]
    mov eax, dword ptr [VEL]
    imul eax, ebx
    mov edx, dword ptr [VEL+4]
    imul edx, ecx
    add eax, edx
    sar eax, 12
    mov word ptr [TMP+8], ax
    mov eax, dword ptr [VEL+4]
    imul eax, ebx
    mov edx, dword ptr [VEL]
    imul edx, ecx
    sub eax, edx
    sar eax, 12
    mov word ptr [TMP+12], ax
    mov eax, dword ptr [VEL+8]
    mov word ptr [TMP+10], ax
    call free_nut
    test eax, eax
    je throw_end
    mov dword ptr [eax+0x7c], esi
    push TMP+8
    push dword ptr [ebp+12]
    push eax
    call 0x419400
    add esp, 12
    inc dword ptr [TMP+4]
    cmp dword ptr [TMP+4], 4
    jl walnut
throw_end:
    popad
    pop ebp
    ret
angles:
    .short 4056, 570, 4056, -570, 3937, 1129, 3937, -1129

free_nut:                           # -> eax = a shot ready to be thrown or 0; keeps esi, ebp
    xor ecx, ecx
nut_try:
    mov eax, dword ptr [NUTS+ecx*4]
    test eax, eax
    je nut_new
    cmp dword ptr [eax+4], 3
    je nut_again
    inc ecx
    cmp ecx, {WALNUTS}
    jl nut_try
    xor eax, eax
    ret
nut_new:
    mov eax, dword ptr [0x480dc8]
    cmp eax, 100
    jge nut_none
    shl eax, 7
    add eax, dword ptr [0x46f7f8]
    mov dword ptr [NUTS+ecx*4], eax
    push eax
    push 0
    push dword ptr [ebp+12]
    push 0
    call 0x417bd0
    add esp, 12
    pop eax
    ret
nut_none:
    xor eax, eax
    ret
nut_again:
    push edi
    mov edx, eax
    lea edi, [edx+0x2c]             # speed and forces
    mov ecx, 4
    xor eax, eax
    rep stosd
    lea edi, [edx+0x5c]
    mov ecx, 8
    rep stosd                       # 5c..7b: flags, spin, owner
    mov byte ptr [edx+0x5e], 1
    mov eax, dword ptr [edx+0x48]
    mov byte ptr [eax+1], 1
    mov eax, dword ptr [edx+0x4c]
    mov byte ptr [eax+1], 1
    mov eax, edx
    pop edi
    ret
"""


def main():
    import keystone
    ks = keystone.Ks(keystone.KS_ARCH_X86, keystone.KS_MODE_32)
    # the labels of the entry points are read back from a table in front of the code
    table = 'jmp reset\njmp update\njmp throw\n'
    lines = [ln.split('#')[0].rstrip() for ln in (table + SOURCE).splitlines()]
    code = bytes(ks.asm('\n'.join(ln for ln in lines if ln.strip()), ORG)[0])
    if ORG + len(code) > END:
        raise SystemExit(f'{len(code)} bytes: too long')
    entry, o = [], 0
    for _ in range(3):
        n = 2 if code[o] == 0xeb else 5
        entry.append(ORG + o)
        o += n
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, 'items_code.py'), 'w', newline='\n') as f:
        f.write('"""Machine code of the patch `track_items`, made by items_asm.py - do not edit."""\n')
        f.write(f'ORG = {ORG:#x}\nRESET, UPDATE, THROW = {", ".join(f"{e:#x}" for e in entry)}\n')
        f.write('CODE = bytes.fromhex(\n')
        h = code.hex()
        f.write('\n'.join(f"    '{h[i:i + 100]}'" for i in range(0, len(h), 100)) + ')\n')
    print(f'{len(code)} bytes, room for {END - ORG}')


if __name__ == '__main__':
    main()
