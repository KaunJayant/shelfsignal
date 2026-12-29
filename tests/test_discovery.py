import unittest

from catalog import MAX_OFFERS, MAX_PRODUCTS, offer_id, parse_catalog, parse_sources


PRODUCTS = "sku,title,price,cost,currency\n"
LISTINGS = "store,offer_title,offer_price,in_stock,currency\n"
PRODUCT = 'CAM,"Mirrorless Camera, Black",420.00,290,USD\n'
LISTING = "Photo Hub,Black Mirrorless Camera,398.50,yes,usd\n"


class DiscoveryTests(unittest.TestCase):
    def test_normalized_unpaired_rows_and_compatible_ids(self):
        products, listings = parse_sources(
            "\ufeff" + PRODUCTS + PRODUCT + "X,Camera Bag,40,0, usd \n",
            LISTINGS + LISTING + "Photo   Hub,Camera Bag,25, NO ,USD\n",
        )
        self.assertEqual([p["id"] for p in products], ["CAM", "X"])
        self.assertEqual(products[1]["offers"], [])
        self.assertEqual(
            listings[1],
            {
                "store": "Photo Hub",
                "title": "Camera Bag",
                "price": 25.0,
                "in_stock": False,
            },
        )
        paired = parse_catalog(
            "sku,title,price,cost,currency,store,offer_title,offer_price,in_stock\n"
            + PRODUCT.strip()
            + ","
            + LISTING.rsplit(",", 1)[0]
        )[0]
        offer = paired["offers"].pop()
        self.assertEqual(paired, products[0])
        self.assertEqual(
            offer.pop("id"), offer_id("CAM", "Photo Hub", "Black Mirrorless Camera")
        )
        self.assertEqual(offer, listings[0])

    def test_duplicate_sources(self):
        with self.assertRaisesRegex(ValueError, "Products CSV: Line 3: duplicate SKU"):
            parse_sources(PRODUCTS + PRODUCT * 2, LISTINGS + LISTING)
        with self.assertRaisesRegex(
            ValueError, "Listings CSV: Line 3: duplicate listing"
        ):
            parse_sources(
                PRODUCTS + PRODUCT,
                LISTINGS + LISTING + LISTING.lower().replace("398", "299"),
            )

    def test_all_rows_share_a_single_currency(self):
        with self.assertRaisesRegex(ValueError, "Listings CSV: Line 2: .*USD"):
            parse_sources(PRODUCTS + PRODUCT, LISTINGS + LISTING.replace("usd", "GBP"))
        with self.assertRaisesRegex(ValueError, "Products CSV: Line 3: .*USD"):
            parse_sources(PRODUCTS + PRODUCT + "X,Camera,4,2,EUR\n", LISTINGS + LISTING)

    def test_validation_identifies_file(self):
        for text in [
            "",
            PRODUCTS,
            LISTINGS + LISTING,
            PRODUCTS + PRODUCT.replace("420", "NaN"),
        ]:
            with (
                self.subTest(text=text),
                self.assertRaisesRegex(ValueError, "Products CSV"),
            ):
                parse_sources(text, LISTINGS + LISTING)
        for text in [
            "",
            LISTINGS,
            PRODUCTS + PRODUCT,
            LISTINGS + LISTING.replace("yes", "?"),
        ]:
            with (
                self.subTest(text=text),
                self.assertRaisesRegex(ValueError, "Listings CSV"),
            ):
                parse_sources(PRODUCTS + PRODUCT, text)

    def test_limits(self):
        products = PRODUCTS + "".join(f"{i}{PRODUCT}" for i in range(MAX_PRODUCTS))
        listings = LISTINGS + "".join(f"{i}{LISTING}" for i in range(MAX_OFFERS))
        catalog, offers = parse_sources(products, listings)
        self.assertEqual((len(catalog), len(offers)), (50, 500))
        with self.assertRaisesRegex(ValueError, "50 products"):
            parse_sources(products + PRODUCT, listings)
        with self.assertRaisesRegex(ValueError, "500 listings"):
            parse_sources(products, listings + LISTING)
