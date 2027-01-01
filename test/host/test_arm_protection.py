"""test/host/test_arm_protection.py | Corrupt independent ArmVirt observations.

These small synthetic maps exercise the reader without firmware or a VM.
See ../../hal/docs/arm.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import pack_into, unpack
import unittest

from test.virt.protection import check_devices, check_frame, check_loader_read, inventory, walk


def frame_samples(root, page, top):
    fault = dict(X00=page, X09=root, X10=13, X11=13, X12=13, X13=13, SP=top-160)
    wb = 0xff00000000000b80 | page
    live = dict(fault, X09=root + 6 * 4096, X10=wb, X11=wb, X12=31, X13=31)
    read = dict(X00=top-32, X01=165, X09=page, X10=4096, X11=0, SP=top-128)
    read["X02"] = 0
    read.update({f"X{i:02}": 0xa5a5a5a5a5a5a5a5 for i in range(3, 9)})
    clear = dict(read, X01=0)
    clear.update({f"X{i:02}": 0 for i in range(3, 9)})
    return [fault, live, fault.copy()], [read, read.copy(), clear]


class ArmProtection(unittest.TestCase):
    def test_program_charges_views_and_contents(self):
        from test.virt.protection import check_program
        base, page, top = 0x41000000, 0x40000000, 0x41008000
        root, window, program = base+4096, base+8192, base+12288
        slot, job = top-32, top-64
        memory = bytearray(8 * 4096)
        access, checks = [], []
        addresses = [page+i*4096 for i in range(5)]

        def probe(a, ttbr, mode, owner=job, descriptors=(0,)*5):
            wb = 0xff00000000000b80 | a
            par = {"none": (13,)*4, "gap": (15,)*4,
                   "rw": (wb, wb, 31, 31), "ro": (wb, 31, 31, 31)}[mode]
            values = (a, 0, owner, *descriptors, 0, ttbr, *par)
            access.append(dict(SP=top-256, **{f"X{i:02}": v for i, v in enumerate(values)}))

        def compare(parts):
            code = bytes.fromhex("000840b9c0035fd6")
            record = bytes.fromhex("4d444c50010030003000000000000000") + (3*4096).to_bytes(8, "little")*2 + bytes(16)
            for i, (a, data) in enumerate(zip((page+4096, page+8192, page+16384), (code, record, b""))):
                prefix = data if i < parts else b""
                values = (job+8*i, 0, len(prefix), *unpack("<6Q", prefix.ljust(48, b"\0")), a, 4096, 0)
                checks.append(dict(SP=top-128, **{f"X{n:02}": v for n, v in enumerate(values)}))

        for view, contents in (("fill", (0, 1, 0)), ("off", ()), ("fill", (0,)),
                                ("sealed", (2,)), ("scrub", (0,)), ("off", ())):
            modes = ["gap", "rw", "rw", "gap", "rw"]
            if view == "sealed":
                modes[1] = modes[2] = "ro"
            if view == "off":
                modes = ["none"] * 5
            entries = [a | (0x60000000000787 if m == "ro" else 0x60000000000707)
                       if m in ("ro", "rw") else 0 for a, m in zip(addresses, modes)]
            probe(page, window, "rw", 0)
            probe(page, window, "rw", job, entries)
            for a, mode in zip(addresses, modes):
                probe(a, root if view == "off" else program, mode)
            for populated in contents:
                compare(populated)

        physical = [bytes(4096)] * 3
        args = (memory, base, top, top-80, slot, page, root, window, access, checks, physical)
        self.assertEqual(check_program(*args)["root"], program)
        # Include the retired descriptor, guard, both releases, sealed
        # permissions, the original code at refusal and the exact MDLP.
        for sample, key in ((access[1], "X03"), (access[1], "X06"), (access[1], "X07"),
                            (access[13], "X11"), (access[23], "X10"), (access[24], "X11"),
                            (access[25], "X11"), (access[26], "X10"), (access[27], "X12"),
                            (access[41], "X09"), (checks[3], "X03"), (checks[4], "X11"),
                            (checks[12], "X02"), (checks[13], "X05"), (checks[17], "X11")):
            sample[key] ^= 1
            with self.subTest(key=key, sample=sample), self.assertRaises(ValueError):
                check_program(*args)
            sample[key] ^= 1
        access[-1]["SP"] = job + 16
        with self.assertRaises(ValueError):
            check_program(*args)
        access[-1]["SP"] = top-256
        memory[job-base+23] = 1
        with self.assertRaises(ValueError):
            check_program(*args)
        memory[job-base+23] = 0
        for i in range(3):
            physical[i] = bytes(4095) + b"x"
            with self.assertRaises(ValueError):
                check_program(*args)
            physical[i] = bytes(4096)
        self.assertEqual(check_program(*args)["root"], program)

    def test_charge_must_be_live_at_every_sample_and_at_halt(self):
        base, root, page, top = 0x41000000, 0x4100c000, 0x40000000, 0x41008000
        access, checks = frame_samples(root, page, top)
        final_sp = top - 64

        def observe(slot):
            # Move all three comparison pointers and the actual bytes.
            # Only the stack bounds can distinguish the expired slot.
            image = bytearray(10 * 4096)
            pack_into("<QQ", image, slot - base, page, 4096)
            for sample in checks:
                sample["X00"] = slot
            return check_frame(image, base, root, page, top, final_sp, access, checks, bytes(4096))

        for slot in (final_sp, final_sp + 8, top - 16):
            self.assertEqual(observe(slot), slot)
        for slot in (final_sp - 16, final_sp - 8, final_sp + 4, top - 8):
            with self.subTest(slot=slot), self.assertRaisesRegex(ValueError, "native charge"):
                observe(slot)
        for i, sample in enumerate(access + checks):
            old = sample["SP"]
            sample["SP"] = final_sp + 16
            with self.subTest(sample=i), self.assertRaisesRegex(ValueError, "native charge"):
                observe(final_sp)
            self.assertEqual(observe(sample["SP"]), sample["SP"])
            sample["SP"] = old

    def test_access_probes_charge_and_physical_bytes_must_agree(self):
        root, page, top = 0x4100c000, 0x40000000, 0x41008000
        image = bytearray(10 * 4096)
        pack_into("<QQ", image, 0x7fe0, page, 4096)
        access, checks = frame_samples(root, page, top)
        live, read = access[1], checks[0]
        wb = live["X10"]
        args = (image, 0x41000000, root, page, top, top-64, access, checks)
        self.assertEqual(check_frame(*args, bytes(4096)), top-32)
        for obj, key, wrong in ((access[0], "X10", wb), (live, "X09", root), (live, "X10", wb + 4096),
                                (live, "X11", 31), (live, "X12", wb), (live, "X13", wb),
                                (access[2], "X11", wb), (read, "X01", 0), (checks[1], "X11", 1),
                                (checks[2], "X00", top-16), (checks[2], "X10", 4095),
                                (checks[2], "X02", 8), (read, "X08", 0)):
            before = obj[key]
            obj[key] = wrong
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_frame(*args, bytes(4096))
            obj[key] = before
        for memory in (bytes(4095), bytes(4097), b"x" + bytes(4095), bytes(4095) + b"x"):
            with self.assertRaises(ValueError):
                check_frame(*args, memory)
        image[0x7fe9] = 0
        with self.assertRaises(ValueError):
            check_frame(*args, bytes(4096))

    def test_two_roots_differ_by_one_exclusive_page(self):
        from test.virt.protection import check_window
        base, page = 0x41000000, 0x40000000
        memory = bytearray(10 * 4096)

        def put(table, index, value):
            pack_into("<Q", memory, 4096 * table + index * 8, value)

        for table, index, target in ((0, 0, 1), (1, 1, 2), (2, 8, 3), (1, 0, 4), (4, 72, 5),
                                     (6, 0, 7), (7, 1, 8), (8, 8, 3), (7, 0, 4), (8, 0, 9)):
            put(table, index, base + target * 4096 + 3)
        put(3, 0, base | 0x60000000000787)
        put(5, 0, 0x9000000 | 0x60000000000603)
        put(9, 0, page | 0x60000000000707)
        tables, leaves = walk(memory, base, base, base)
        args = (memory, base, base + 6 * 4096, base, tables, leaves, page)
        saved = bytes(memory)
        self.assertEqual(len(check_window(*args)), 7)
        # The third root can reach only this one external L3. Its final
        # contents must produce exactly the original protected walk.
        put(8, 0, page + 3)
        extra, closed = walk(memory, base, base+6*4096, base, 7, (page, bytes(4096)))
        self.assertIn(page, extra)
        self.assertEqual(closed, leaves)
        put(8, 0, 0)
        put(8, 1, page + 3)
        with self.assertRaises(ValueError):
            walk(memory, base, base+6*4096, base, 7, (page, bytes(4096)))
        for table, index, entry in ((9, 0, 0), (9, 0, page | 0x60000000000747),
                                    (9, 0, page | 0x40000000000707), (9, 0, page | 0x60000000000787),
                                    (9, 1, page | 0x60000000000707), (9, 1, page | 0x60000000001707),
                                    (8, 8, base + 9 * 4096 + 3), (7, 0, 0)):
            memory[:] = saved
            put(table, index, entry)
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                check_window(*args)

    def test_all_translation_edges_are_checked(self):
        base = 0x41000000
        data = bytearray(6 * 4096)

        def put(table, index, value):
            pack_into("<Q", data, 4096 * table + index * 8, value)

        for i, (table, index) in enumerate(((0, 0), (1, 1), (2, 8), (1, 0), (4, 72)), 1):
            put(table, index, base + 4096 * i + 3)
        put(3, 0, base | 0x60000000000787)
        put(5, 0, 0x9000000 | 0x60000000000603)
        saved = bytes(data)
        _, leaves = walk(data, base, base, base)
        self.assertEqual(leaves, {base: 0x60000000000787, 0x9000000: 0x60000000000603})
        for table, index, entry in ((0, 0, base + 3), (0, 2, 3), (1, 2, base + 8195),
                                    (2, 8, base | 1), (3, 1, base | 3), (5, 0, 0x9001003),
                                    (1, 1, 0), (0, 0, base + len(data) + 3)):
            data[:] = saved
            put(table, index, entry)
            with self.subTest(table=table, index=index), self.assertRaises(ValueError):
                walk(data, base, base, base)

    def test_matching_totals_alone_do_not_prove_ownership(self):
        ram = 0x40000000, 128 << 20
        image = bytearray(12 * 4096)
        pack_into("<4I5Q", image, 0, 0x30444d51, 3, 33512, 0, 0x41000000, len(image), 0, 6 * 48, 48)
        pack_into("<I", image, 64, 1)
        for i, (kind, address, pages) in enumerate((
                (7, ram[0], 4096), (1, 0x41000000, 12), (4, 0x4100c000, 3),
                (7, 0x4100f000, 32768 - 4111), (11, 0x4000000, 16384), (11, 0x9010000, 1))):
            pack_into("<II4Q", image, 744 + i * 48, kind, 0, address, 0, pages, 8)
        args = (image, 0, ram, 0x4100c000, 0x4100d000, ram[0], 0x4100e100)
        self.assertEqual(inventory(*args)["conventional"], 32753)
        for sp in (ram[0], 0x41000010, 0x4100c000, 0x4100d020, 0x4100e001):
            with self.subTest(sp=sp), self.assertRaisesRegex(ValueError, "firmware stack"):
                inventory(*args[:-1], sp)
        with self.assertRaisesRegex(ValueError, "candidate"):
            inventory(image, 0, ram, ram[0], *args[4:])
        # Keep the counts and candidate address unchanged. Neither a
        # missing capability nor additional bits match this Arm profile.
        for flags in (0, 4, 15, 8 | (1 << 14)):
            pack_into("<Q", image, 744 + 32, flags)
            with self.subTest(flags=flags), self.assertRaisesRegex(ValueError, "write-back"):
                inventory(*args)
        pack_into("<Q", image, 744 + 32, 8)
        self.assertEqual(inventory(*args)["conventional"], 32753)
        # Change just the program stack's owner or attributes. Keep
        # the earlier table page eligible and all extents disjoint.
        pack_into("<Q", image, 40, 7 * 48)
        pack_into("<Q", image, 744 + 24, 4)
        for kind, flags in ((4, 8), (7, 15)):
            pack_into("<II4Q", image, 744 + 6 * 48, kind, 0, ram[0]+16384, 0, 4092, flags)
            with self.assertRaisesRegex(ValueError, "program backing"):
                inventory(*args)
        pack_into("<Q", image, 40, 6 * 48)
        pack_into("<Q", image, 744 + 24, 4096)
        pack_into("<Q", image, 744 + 3 * 48 + 8, 0x4100e000)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            inventory(*args)

    def test_retained_sector_has_separate_read_only_storage(self):
        sector = b"EFI PART" + bytes(range(8, 100)) + bytes(412)
        base, page = 0x41000000, 4096
        image = bytearray(14 * page)
        record = 2 * page
        image[record + 616:record + 708] = sector[:92]

        def observe():
            check_loader_read(image, base, base + page, base + record, {base + 11 * page}, sector)

        for offset in (0, record + page, 11 * page, 12 * page + 1):
            image[offset:offset + 512] = sector
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "sector"):
                observe()
            image[offset:offset + 512] = bytes(512)
        image[-page:-page + 512] = sector
        observe()
        for byte in (-page + 511, record + 616):
            image[byte] ^= 1
            with self.assertRaisesRegex(ValueError, "sector"):
                observe()
            image[byte] ^= 1
        observe()
        image[-2 * page:-2 * page + 512] = sector
        with self.assertRaisesRegex(ValueError, "sector"):
            observe()

    def test_bus_master_and_queue_checks_are_independent(self):
        pci, nvme = [0] * 36, [0] * 14
        pci[:6] = [0x101b36, 0x100402, 0x01080202, 0, 4, 128]
        pci[13], pci[16], pci[24], pci[32] = 0x40, 0x408011, 0x30001, 0x926010
        nvme[0] = 0x0f0107ff
        state = dict(pci=pci, nvme=nvme)
        view = ('FlatView #2\r\n AS "nvme", root: bus master container\r\n'
                ' Root memory region: (none)\r\n  No rendered FlatView\r\n')
        check_devices(view, state)
        for words, i, mask in ((pci, 1, 4), (pci, 1, 1 << 20), (pci, 13, 4), (pci, 16, 1),
                               (pci, 16, 1 << 8), (pci, 16, 1 << 31), (pci, 24, 1 << 8),
                               (pci, 32, 1), (pci, 34, 1 << 21),
                               (nvme, 5, 1), (nvme, 7, 1), (nvme, 7, 2),
                               (nvme, 10, 4096), (nvme, 13, 1)):
            with self.subTest(word=i, mask=mask):
                words[i] ^= mask
                try:
                    with self.assertRaises(ValueError):
                        check_devices(view, state)
                finally:
                    words[i] ^= mask
                check_devices(view, state)
        for bad in ("", view * 2, view.replace("(none)", "system"), view + "  0000000040000000-..."):
            with self.assertRaises(ValueError):
                check_devices(bad, state)
