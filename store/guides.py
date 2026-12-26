"""Buying and care guides shown at /guides/. Plain text only (no database needed).

To add a guide: copy one block below, give it a new slug, and it appears on /guides/, in the sitemap and gets its own page.
Each section is (heading, [paragraphs]). Keep the wording factual: do not promise how long a finish lasts or claim lab tests.
"""

GUIDES = [
    {
        'slug': 'does-anti-tarnish-jewellery-turn-skin-green',
        'title': 'Does Anti-Tarnish Jewellery Turn Your Skin Green?',
        'description': 'Why jewellery sometimes leaves a green or black mark on skin, what anti-tarnish plating changes, and simple habits that reduce it.',
        'eyebrow': 'Jewellery care',
        'icon': 'fa-droplet',
        'intro': 'A green or dark mark on the skin is one of the most common complaints about fashion jewellery. It looks alarming, but it is usually harmless and easy to understand.',
        'sections': [
            ('Why jewellery leaves a mark', [
                'Many fashion pieces are made on a base metal such as brass or copper alloy. When sweat, moisture, lotion or perfume touches that metal, it can react and form a thin green or dark layer. That layer rubs off on the skin.',
                'The mark is a surface reaction of the metal. It does not mean the jewellery is unsafe for everyone, but it does mean the protective layer on top has worn thin or never fully covered the metal.',
            ]),
            ('What anti-tarnish plating changes', [
                'Anti-tarnish plating adds a protective coating over the metal, so less sweat and air reach the base. This slows the reaction and helps the piece keep its shine for longer.',
                'No coating lasts forever. Daily friction, water, sweat and chemicals slowly wear it down, which is why care matters as much as the plating itself.',
            ]),
            ('Habits that help', [
                'Put jewellery on last, after perfume, hairspray, body lotion and make-up. Take it off before bathing, swimming, workouts and sleep.',
                'Wipe each piece with a soft dry cloth after wearing, so sweat and skin oils do not stay on it.',
                'Store pieces separately in a dry pouch or box, away from humidity and direct sun.',
            ]),
            ('If your skin is sensitive', [
                'Skin reacts differently from person to person. If you know you react to certain metals, choose simple designs, wear a piece for a short time first, and stop wearing it if you notice itching or redness.',
                'If you are unsure, message us on WhatsApp before ordering and we will help you choose.',
            ]),
        ],
        'faqs': [
            ('Why did my new earrings leave a green mark?', 'Usually sweat or moisture reacted with the metal under the plating. Wipe the piece dry after each wear and keep perfume away from it.'),
            ('Can I wear anti-tarnish jewellery every day?', 'Yes, many people do. Remove it before bathing or workouts, wipe it dry after wearing and store it dry to help the finish last longer.'),
        ],
        'links': [('Shop earrings', 'store:collection_detail', 'earrings'), ('Shop necklaces', 'store:collection_detail', 'necklaces')],
    },
    {
        'slug': 'how-to-make-anti-tarnish-plating-last-longer',
        'title': 'How to Make Anti-Tarnish Plating Last Longer',
        'description': 'How long plated jewellery keeps its shine depends on how you wear and store it. Here is what wears plating down and how to slow it.',
        'eyebrow': 'Jewellery care',
        'icon': 'fa-shield-halved',
        'intro': 'People often ask how long anti-tarnish jewellery lasts. There is no single honest number, because the answer depends mostly on how the piece is worn, cleaned and stored.',
        'sections': [
            ('What wears plating down', [
                'Water and long showers, sweat from workouts, swimming pools, perfumes, hand sanitiser, cleaning products and rubbing against clothes or other jewellery all thin the coating over time.',
                'Pieces you wear every day will show wear sooner than pieces kept for occasions. Rings and bracelets wear faster because they touch surfaces more often.',
            ]),
            ('A simple routine', [
                'After wearing, wipe the piece with a soft dry cotton or microfibre cloth. This takes ten seconds and removes sweat and skin oils.',
                'Store each piece separately in its pouch or velvet box so pieces do not scratch each other. Keep them away from damp bathrooms.',
                'Rotate your jewellery instead of wearing the same pair every day.',
            ]),
            ('What to avoid', [
                'Avoid water, perfume, lotion, chlorine and harsh cleaning products. Do not use abrasive cleaners, toothpaste or rough cloths, which can scratch the finish.',
            ]),
            ('A realistic expectation', [
                'Anti-tarnish plating slows down tarnishing. It does not make a piece permanent. With gentle care, a piece keeps its look for longer; with heavy daily exposure to water and sweat, the finish will wear sooner.',
            ]),
        ],
        'faqs': [
            ('Is anti-tarnish jewellery waterproof?', 'We do not recommend wearing it in water. Light splashes will not harm it, but swimming, long showers and workouts shorten the life of the finish.'),
            ('Should I clean my jewellery every day?', 'A quick wipe with a dry soft cloth after wearing is enough for daily care.'),
        ],
        'links': [('Browse all collections', 'store:collections', None)],
    },
    {
        'slug': 'what-is-demi-fine-jewellery',
        'title': 'What Is Demi-Fine Jewellery? A Simple Guide for India',
        'description': 'Demi-fine jewellery sits between costume and fine jewellery. Learn what the term means, how it differs, and how to choose pieces.',
        'eyebrow': 'Buying guide',
        'icon': 'fa-gem',
        'intro': 'You may have seen the term demi-fine on jewellery websites. It is not a legal grade like 22K gold, so it helps to know what people usually mean by it.',
        'sections': [
            ('The simple meaning', [
                'Demi-fine jewellery sits between inexpensive costume jewellery and expensive fine jewellery made of solid gold, platinum or natural diamonds.',
                'It usually combines better design and finishing than costume pieces with a lower price than fine jewellery. Pieces are typically made on a base metal and finished with plating, stones or crystals, and are meant to be worn often.',
            ]),
            ('How it compares', [
                'Costume jewellery is made for a few wears and a low price. Fine jewellery is an investment that keeps metal value. Demi-fine is for people who want a polished look for everyday and festive wear without the price of solid gold.',
                'Because there is no fixed standard for the word, always read the product page: what the base metal is, what the finish is, and how to care for it.',
            ]),
            ('How to choose well', [
                'Look at the photos closely and read the description for metal, finish and size. Check the clasp and the posts on earrings.',
                'Pick designs that you will wear many times, such as studs, hoops, simple chains and adjustable rings, then add a statement set for occasions.',
                'Follow the care instructions so the finish lasts longer.',
            ]),
        ],
        'faqs': [
            ('Is demi-fine jewellery real gold?', 'Not usually. Most demi-fine pieces are plated and not solid gold. Check each product description for the exact materials.'),
            ('Is demi-fine good for weddings and festivals?', 'Yes. Many people wear demi-fine sets to weddings and festive events because they look polished and cost far less than fine jewellery.'),
        ],
        'links': [('Shop all jewellery', 'store:collections', None)],
    },
    {
        'slug': 'what-jewellery-to-wear-for-haldi-ceremony',
        'title': 'What Jewellery to Wear for a Haldi Ceremony',
        'description': 'Ideas for haldi ceremony jewellery for guests and the bride: colours, lightweight styles and practical tips for a messy, joyful event.',
        'eyebrow': 'Occasion guide',
        'icon': 'fa-sun',
        'intro': 'Haldi is a bright, playful and sometimes messy ceremony. The right jewellery is light, colourful and easy to wear, and it does not mind a few splashes.',
        'sections': [
            ('Colours that suit the day', [
                'Haldi is all about yellow, so gold tones, pearls, soft whites and floral designs look natural. Green, orange and pink also pair well with yellow outfits.',
                'Choose one statement piece, such as a pair of jhumkas or a layered necklace, and keep the rest simple.',
            ]),
            ('Keep it light and practical', [
                'You will be moving, hugging and possibly getting turmeric on yourself. Lightweight earrings and simple necklaces are more comfortable than heavy sets.',
                'Turmeric can stain. Many people prefer to wear plain gold-toned or pearl pieces that are easy to wipe, and keep their heavier jewellery for the evening functions.',
            ]),
            ('Ideas for the bride', [
                'Brides often choose floral jewellery or delicate gold-toned sets in the haldi tradition. If you will be wearing it during the ceremony, pick pieces you do not mind getting marked and wipe them gently afterwards.',
            ]),
            ('Ideas for guests', [
                'Pearl or gold-toned drop earrings, a slim choker or a pair of stacked bracelets pair well with a yellow or pastel outfit.',
                'Wipe your jewellery with a soft cloth after the event and store it dry.',
            ]),
        ],
        'faqs': [
            ('Can I wear heavy jewellery to a haldi?', 'You can, but lighter pieces are more comfortable and easier to clean if turmeric touches them.'),
            ('What jewellery goes with a yellow outfit?', 'Gold tones, pearls, white stones and green or pink accents all work well with yellow.'),
        ],
        'links': [('Shop haldi and mehendi jewellery', 'store:collections_occasion', 'haldi-mehendi')],
    },
    {
        'slug': 'how-to-clean-gold-plated-jewellery-at-home',
        'title': 'How to Clean Gold-Plated Jewellery at Home',
        'description': 'A gentle, safe way to clean gold-plated and anti-tarnish jewellery at home, and the cleaning methods to avoid.',
        'eyebrow': 'Jewellery care',
        'icon': 'fa-wand-magic-sparkles',
        'intro': 'Plated jewellery needs gentle cleaning. Strong cleaners and rubbing can remove the very layer that gives the piece its colour and shine.',
        'sections': [
            ('What you need', [
                'A soft cotton or microfibre cloth, a very small amount of mild soap, lukewarm water and a clean dry towel.',
            ]),
            ('Step by step', [
                'First, wipe the piece with a dry soft cloth to remove skin oils and dust. This is often enough.',
                'If it is still dull, mix a drop of mild soap in lukewarm water and dip the cloth, then gently wipe the piece. Do not soak jewellery that has glued stones or pearls.',
                'Wipe off any soap with a cloth dampened in plain water, then dry the piece completely with a dry towel. Leave it open to air for a few minutes before storing.',
            ]),
            ('What not to use', [
                'Avoid toothpaste, baking soda, silver dips, alcohol, bleach, abrasive cloths and ultrasonic cleaners. They can scratch or strip the plating.',
                'Do not rub hard. Gentle wiping is always better than scrubbing.',
            ]),
            ('Store it well afterwards', [
                'Keep each piece in its own pouch or box in a dry place. Moisture is the main reason jewellery loses its shine.',
            ]),
        ],
        'faqs': [
            ('Can I clean plated jewellery with water?', 'Briefly and gently, yes, as described above. Always dry it fully afterwards and never soak it.'),
            ('How often should I clean it?', 'Wipe it with a dry cloth after each wear. Do a gentle soap-water wipe only when it looks dull.'),
        ],
        'links': [('Browse all collections', 'store:collections', None)],
    },
]

GUIDES_BY_SLUG = {g['slug']: g for g in GUIDES}
