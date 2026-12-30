/* (Wondershot) The achievements: the one list. The game's side (wonder_achievements.c), the menus (gpu/vk/menu_achievements.inc)
   and the list for RecompLauncher (scripts/achievements.py, which also draws the icons) all read it, so none can say another
   thing than the others.

   ACH(id, event, title, description, category, points, type, bonus, secret, target, icon)
     id        the achievement's number in RecompLauncher's list, never used again for another one
     event     its name in the saved progress and what the SDK sends. Never changed once released
     title, description  English, the text ids of gpu/vk/menu_i18n.h
     category  ACH_CAT(...) below
     points    5, 10, 25 or 50: also the difficulty its colour shows (easy green, medium blue, hard yellow, expert red)
     type      PROGRESSION (the way to the end), WIN (the end), or NONE
     bonus     1: not needed for the set's completion (more players, or beyond the game's own completion)
     secret    1: title and description hidden in the menus until it is unlocked
     target    what its progress counts to, 1 when it has none
     icon      the drawing's name (scripts/achievements.py)

   Texts between ACH_CAT( ) and ACH( ) are ours, not the game's. A place's name is the game's own in every language. */
#ifndef ACH_CAT
#define ACH_CAT(id, title, icon)
#endif
#ifndef ACH
#define ACH(id, event, title, description, category, points, type, bonus, secret, target, icon)
#endif

ACH_CAT(STORY, "Story", "cat_story")
ACH_CAT(COLLECTION, "Collection", "cat_collection")
ACH_CAT(BELLABEL, "Bellabel Park", "cat_bellabel")
ACH_CAT(CHALLENGE, "Challenges", "cat_challenge")
ACH_CAT(COINS, "Coins", "cat_coins")
ACH_CAT(TOGETHER, "Together", "cat_together")

ACH(1, "story_first_course", "Into the Kingdom", "Clear your first course.", STORY, 5, PROGRESSION, 0, 0, 1, "sprout")
ACH(2, "story_world_1", "Solid as a Rock", "Get the Royal Seed of Pipe-Rock Plateau.", STORY, 10, PROGRESSION, 0, 0, 1, "world1")
ACH(3, "story_world_2", "Head in the Clouds", "Get the Royal Seed of Fluff-Puff Peaks.", STORY, 10, PROGRESSION, 0, 0, 1, "world2")
ACH(4, "story_world_3", "Trial by Waterfall", "Get the Royal Seed of Shining Falls.", STORY, 10, PROGRESSION, 0, 0, 1, "world3")
ACH(5, "story_world_4", "Hot on the Trail", "Get the Royal Seed of Sunbaked Desert.", STORY, 10, PROGRESSION, 0, 0, 1, "world4")
ACH(6, "story_world_5", "Not So Mushy After All", "Get the Royal Seed of Fungi Mines.", STORY, 10, PROGRESSION, 0, 0, 1, "world5")
ACH(7, "story_world_6", "Too Hot to Handle", "Get the Royal Seed of Deep Magma Bog.", STORY, 10, PROGRESSION, 0, 0, 1, "world6")
ACH(8, "story_bowser", "Show's Over", "Defeat Bowser and save the Flower Kingdom.", STORY, 25, WIN, 0, 1, 1, "crown")

ACH(9, "seeds_30", "Green Thumb", "Collect 30 Wonder Seeds.", COLLECTION, 5, NONE, 0, 0, 30, "seed")
ACH(10, "seeds_120", "Seed Money", "Collect 120 Wonder Seeds.", COLLECTION, 10, NONE, 0, 0, 120, "seeds")
ACH(11, "seeds_all", "Full Bloom", "Collect every Wonder Seed in the Flower Kingdom.", COLLECTION, 50, NONE, 0, 0, 224, "bloom")
ACH(12, "flower_coins_50", "Worth Ten Times More", "Collect 50 different 10-flower coins.", COLLECTION, 5, NONE, 0, 0, 50, "flowercoin")
ACH(13, "flower_coins_all", "No Petal Unturned", "Collect every 10-flower coin.", COLLECTION, 50, NONE, 0, 0, 303, "flowercoins")
ACH(14, "poles_20", "Reaching New Heights", "Reach the very top of the Goal Pole in 20 courses.", COLLECTION, 10, NONE, 0, 0, 20, "pole")
ACH(15, "poles_all", "Top of Every Pole", "Reach the very top of every Goal Pole.", COLLECTION, 25, NONE, 0, 0, 88, "poles")
ACH(16, "secret_exit", "The Road Less Traveled", "Find a secret exit in a course.", COLLECTION, 5, NONE, 0, 0, 1, "signpost")
ACH(17, "secret_exits_all", "Nothing Left to Hide", "Find every secret exit.", COLLECTION, 25, NONE, 0, 0, 10, "signposts")
ACH(18, "badges_8", "Well Equipped", "Acquire 8 different badges.", COLLECTION, 5, NONE, 0, 0, 8, "badge")
ACH(19, "badges_all", "Badge of Honor", "Acquire every badge.", COLLECTION, 25, NONE, 0, 0, 42, "badges")
ACH(20, "standees_12", "Standing Ovation", "Collect 12 different standees.", COLLECTION, 5, NONE, 0, 0, 12, "standee")
ACH(21, "standees_all", "It's a Full House", "Collect every standee.", COLLECTION, 25, NONE, 0, 0, 156, "standees")
ACH(22, "special_first", "Something Special", "Clear a Special World course.", COLLECTION, 10, NONE, 0, 1, 1, "sparkle")
ACH(23, "special_all", "Beyond Special", "Clear nine Special World courses.", COLLECTION, 50, NONE, 0, 1, 9, "sparkles")
ACH(24, "expert_badges", "Badge Behavior", "Clear every Expert Badge Challenge.", COLLECTION, 25, NONE, 0, 0, 6, "expert")

ACH(25, "bellabel_arrive", "Admission: One", "Defeat your first Koopaling.", BELLABEL, 10, NONE, 0, 0, 1, "ticket")
ACH(26, "bellabel_koopalings", "Troublemakers Shown Out", "Defeat all seven Koopalings.", BELLABEL, 25, NONE, 0, 0, 7, "ferris")
ACH(27, "brigade_10", "Fall In!", "Clear 10 Toad Brigade Training courses.", BELLABEL, 5, NONE, 0, 0, 10, "whistle")
ACH(28, "brigade_all", "Brigade Captain", "Clear every Toad Brigade Training course.", BELLABEL, 25, NONE, 0, 0, 84, "medalstar")
ACH(29, "decor_all", "Park in Full Color", "Collect every type of decorative flower in Bellabel Park.", BELLABEL, 25, NONE, 0, 0, 26, "flowerbed")
ACH(30, "band_all", "Strike Up the Band", "Gather every instrument flower for the Poplin Band.", BELLABEL, 10, NONE, 0, 0, 12, "note")
ACH(31, "dual_first", "Two for One", "Collect a Dual Badge Flower.", BELLABEL, 5, NONE, 0, 0, 1, "dual")
ACH(32, "dual_all", "Double Everything", "Collect every Dual Badge Flower.", BELLABEL, 25, NONE, 0, 0, 17, "duals")
ACH(33, "all_medals", "A Wonder to Behold", "Earn all seven medals.", BELLABEL, 50, NONE, 0, 0, 7, "medals")

ACH(34, "clean_castle", "Polished Performance", "Clear a palace from start to finish without taking damage.", CHALLENGE, 25, NONE, 0, 0, 1, "shield")
ACH(35, "clean_special", "Untouchable", "Clear a Special World course from start to finish without taking damage.", CHALLENGE, 25, NONE, 0, 1, 1, "feather")
ACH(36, "clean_streak", "On a Roll", "Clear 5 different courses in a row without taking damage.", CHALLENGE, 25, NONE, 0, 0, 5, "streak")
ACH(37, "all_in_one", "Everything in One Go", "Collect all three 10-flower coins and reach the very top of the Goal Pole in a single run of a course.", CHALLENGE, 10, NONE, 0, 0, 1, "trio")
ACH(38, "small_goal", "Small but Mighty", "Clear a course in Small form from start to finish.", CHALLENGE, 10, NONE, 0, 0, 1, "small")
ACH(39, "no_coins", "Money Isn't Everything", "Reach the Goal Pole without collecting a single coin.", CHALLENGE, 10, NONE, 0, 0, 1, "nocoin")
ACH(40, "no_badge_palace", "Who Needs a Badge?", "Clear a palace with no badge equipped.", CHALLENGE, 10, NONE, 0, 0, 1, "nobadge")
ACH(41, "final_final", "The Very Last Word", "Clear The Final-Final Test: Badge Marathon.", CHALLENGE, 50, NONE, 1, 1, 1, "trophy")

ACH(42, "coins_100", "Pocket Change", "Collect 100 coins in total.", COINS, 5, NONE, 0, 0, 100, "coin")
ACH(43, "coins_1000", "Making Bank", "Collect 1,000 coins in total.", COINS, 10, NONE, 0, 0, 1000, "coins")
ACH(44, "coins_10000", "Coin Connoisseur", "Collect 10,000 coins in total.", COINS, 25, NONE, 0, 0, 10000, "coinbag")
ACH(45, "coins_100000", "Flower Kingdom Fortune", "Collect 100,000 coins in total.", COINS, 50, NONE, 1, 0, 100000, "chest")

ACH(46, "coop_clear", "Better Together", "Clear a course with another player.", TOGETHER, 5, NONE, 1, 0, 1, "friends")
ACH(47, "coop_clean", "Leave No One Behind", "Clear a course with two or more players without anyone being KO'd.", TOGETHER, 10, NONE, 1, 0, 1, "helping")
ACH(48, "online_clear", "Same Course, Miles Apart", "Clear a course in an Online Campaign.", TOGETHER, 10, NONE, 1, 0, 1, "globe")

#undef ACH_CAT
#undef ACH
