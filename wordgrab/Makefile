# Word Grab: the words in a picture, read on this PC.
#
#   make build     build/wordgrab, the program the shell and Big Bro start for one picture
#   make test      drawn pictures only, never the screen
#   make ready     prebuilt/wordgrab, the copy a release carries, so that a PC compiles nothing. Run it in the package builder
#                  (qoopa/packaging/README.md) after any change here or in engine/, and commit both files in prebuilt/.
#
# Linked: the C++ library, and ZXing (in the release already, LibreOffice needs it) for QR codes and barcodes.
CXX      := g++
OPT      ?= -O3
BUILD    ?= build
CXXFLAGS := -std=c++20 $(OPT) -Wall -Wextra -fvisibility=hidden
LDFLAGS  := -pthread -Wl,-z,now -Wl,-z,relro -Wl,--as-needed
PARTS    := $(BUILD)/letters.o $(BUILD)/lines.o $(BUILD)/words.o

# Same bytes from the same compiler, wherever it runs.
READY    := -ffile-prefix-map=$(CURDIR)=. -fno-ident -march=x86-64 -mtune=generic

ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

build: $(BUILD)/wordgrab
$(BUILD)/%.o: engine/%.cpp $(wildcard engine/*.hpp)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -c $< -o $@
$(BUILD)/wordgrab: $(BUILD)/main.o $(PARTS)
	$(CXX) $(OPT) -s $^ $(LDFLAGS) -lZXing -o $@
test: build
	@"$(CURDIR)/../tools/testguard" check
	WORDGRAB=$(abspath $(BUILD))/wordgrab python3 -B test/t_wordgrab.py
ready:
	$(MAKE) build OPT="$(OPT) $(READY)" LDFLAGS="$(LDFLAGS) -Wl,--build-id=none"
	install -Dm755 $(BUILD)/wordgrab prebuilt/wordgrab
	sha256sum Makefile engine/* | sha256sum > prebuilt/source

.PHONY: build test ready
