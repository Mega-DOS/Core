"""test/host/test_arm_protection.py | Corrupt independent ArmVirt observations.

These small synthetic maps exercise the reader without firmware or a VM.
See ../../hal/docs/arm.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

from struct import pack_into
import unittest

from test.virt.protection import check_devices, check_loader_read, inventory, walk


class ArmProtection(unittest.TestCase):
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
