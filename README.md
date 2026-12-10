# Bird frame

A 7.5" e-paper frame that shows a bird recently seen near home or work,
drawn as a 19th-century natural-history plate, with a short message.

- `cloud/` - the scheduled job: eBird sightings -> chosen bird -> 4-grey picture.
- `.github/workflows/update-frame.yml` - runs it every 30 minutes and publishes
  the picture to the `frame` branch.
- `firmware/BirdFrame/` - Arduino code for the Seeed XIAO ePaper EE05 board.

Repository secrets: `EBIRD_API_KEY`, `AREAS`
(e.g. `home:51.50,-0.12;work:51.45,0.37`). Private sightings show as "near home" / "near work".
Change the message, timing or radius in `cloud/settings.json`.

Test locally: `pip install pillow && python cloud/birdframe.py --fixture cloud/tests/fixture.json --out out`

Credits: bird plates via the Fugleramme project (CC BY-SA 4.0, see
`cloud/assets/ATTRIBUTION-plates.md`); fonts EB Garamond, Cormorant Garamond and
Crimson Text (SIL Open Font License); sightings from eBird (Cornell Lab of Ornithology).
