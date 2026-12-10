// ---- Settings ---------------------------------------------------------------

// Where the picture lives.
#define FRAME_BASE_URL "https://raw.githubusercontent.com/fpk24/bird-frame/frame/"

// Where firmware updates live (built by GitHub from the firmware folder).
#define FIRMWARE_BASE_URL "https://raw.githubusercontent.com/fpk24/bird-frame/firmware/"

// Install firmware updates over Wi-Fi. Set to false to keep a USB-uploaded copy.
#define AUTO_UPDATE true

// How often the frame looks for a firmware update (and always when plugged in).
#define FIRMWARE_CHECK_EVERY_HOURS 6

// Read-only GitHub token, only needed if the repository is made private.
#define GITHUB_TOKEN ""

// How often the frame checks for a new picture.
#define CHECK_EVERY_MINUTES 15

// Name of the Wi-Fi network the frame creates when it needs setting up.
#define SETUP_NETWORK_NAME "BirdFrame-Setup"
