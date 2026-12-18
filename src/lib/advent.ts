/** An ornament that can hang on the Christmas tree. */
export type AdventOrnament = { type: "bauble"; id: string } | { type: "emoji"; char: string };

/** Behind each advent door, December 1 to 25: a message and a new ornament for the tree. */
export const ADVENT: { title: string; text: string; ornament: AdventOrnament; name: string }[] = [
  { title: "The season begins", text: "Welcome to Queens Christmas! Open a door every day for a new ornament.", ornament: { type: "emoji", char: "🌸" }, name: "Cherry blossom" },
  { title: "Hang it high", text: "Your first decorating day. Hang something on the tree!", ornament: { type: "bauble", id: "rose" }, name: "Rose bauble" },
  { title: "Share a bloom", text: "Check the Requests page: someone may be hoping for a flower you have spare.", ornament: { type: "emoji", char: "🌷" }, name: "Tulip" },
  { title: "G-Comp spirit", text: "Every quest counts. Pick one off the G-Comp board today.", ornament: { type: "emoji", char: "⭐" }, name: "Star" },
  { title: "Gift codes", text: "Peek at the Codes page in case a holiday gift code has appeared.", ornament: { type: "emoji", char: "🎁" }, name: "Present" },
  { title: "Cosy corner", text: "Grab a warm drink and tend your garden for five quiet minutes.", ornament: { type: "emoji", char: "🍪" }, name: "Cookie" },
  { title: "Garden tour", text: "Post a screenshot of your festive garden in Discord.", ornament: { type: "bauble", id: "silver" }, name: "Silver bauble" },
  { title: "Tick your flowers", text: "Update your collection on the Me page so guildmates know who to ask.", ornament: { type: "emoji", char: "🌼" }, name: "Daisy" },
  { title: "Snow day", text: "Let it snow! Even the flowers deserve a rest today.", ornament: { type: "emoji", char: "❄️" }, name: "Snowflake" },
  { title: "Lend a hand", text: "Help a newer guildmate with a flower or a tip.", ornament: { type: "emoji", char: "🦋" }, name: "Butterfly" },
  { title: "Garden carols", text: "Hum your favourite carol while you water. Nobody can hear you.", ornament: { type: "emoji", char: "🔔" }, name: "Bell" },
  { title: "Long live the Queens", text: "Thank a President, VP or Steward for keeping the guild blooming.", ornament: { type: "bauble", id: "amethyst" }, name: "Amethyst bauble" },
  { title: "Cookie break", text: "Bake (or eat) something sweet. Gardening is hungry work.", ornament: { type: "emoji", char: "🍭" }, name: "Lollipop" },
  { title: "Halfway there", text: "Fourteen doors open, eleven to go. Keep going!", ornament: { type: "emoji", char: "🌻" }, name: "Sunflower" },
  { title: "Rare find", text: "Search the Flowers page for one you've never seen, and wish for it.", ornament: { type: "emoji", char: "🌹" }, name: "Rose" },
  { title: "Bundle up", text: "Check in on a guildmate you haven't heard from in a while.", ornament: { type: "emoji", char: "🧦" }, name: "Stocking" },
  { title: "Light a candle", text: "For the friends we've made in this little garden of ours.", ornament: { type: "emoji", char: "🕯️" }, name: "Candle" },
  { title: "Deck the garden", text: "Rearrange your decorations. A fresh look for the holidays.", ornament: { type: "emoji", char: "🎀" }, name: "Bow" },
  { title: "Snow friend", text: "Build a snowman, then build your tree.", ornament: { type: "emoji", char: "⛄" }, name: "Snowman" },
  { title: "Reindeer games", text: "A friendly race: who can finish the most G-Comp quests this week?", ornament: { type: "emoji", char: "🦌" }, name: "Reindeer" },
  { title: "Longest night", text: "The days get longer from here, and so do the gardens.", ornament: { type: "emoji", char: "🌺" }, name: "Hibiscus" },
  { title: "Wrap it up", text: "Spare a flower for a guildmate's request as a little gift.", ornament: { type: "emoji", char: "💐" }, name: "Bouquet" },
  { title: "Two more sleeps", text: "Make sure your tree is merry and bright for the vote!", ornament: { type: "emoji", char: "🎅" }, name: "Santa" },
  { title: "Christmas Eve", text: "Thank you for being part of the Queens this year. Post your tree in Discord!", ornament: { type: "emoji", char: "🌟" }, name: "Glowing star" },
  { title: "Merry Christmas, Queens!", text: "Wishing you and your garden a joyful, blooming Christmas. Here's the crown jewel.", ornament: { type: "emoji", char: "👑" }, name: "Queen's crown" },
];
