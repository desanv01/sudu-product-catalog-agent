# Demo design

The terminal shows the agent’s visible output while the adjacent reading note points to the decision that matters in that beat.

Use a 1920 × 1080 canvas at 30 frames per second. Set the canvas in warm paper (`#FFFDF8`), with navy (`#082D3F`) terminals and headings and teal (`#087C79`) accents. Use Garamond for headings, Inter for notes, and JetBrains Mono for captured command output. Store all fonts locally.

Keep the replay dominant and maintain its position between beats. Mark omitted transcript lines explicitly. The footer stays below the terminal. Use hard cuts at observable CLI state changes. A thin progress line uses the `stat-bars-and-fills` scale transform to show position within each standalone video.
