# High Five: hands in front of the camera, read on this PC.
#
#   make build                 build/highfive, the helper that Big Bro and Kickflip start
#   make test                  the runtime, the gestures and the helper, with drawn hands only (never a camera)
#
# Nothing outside the C++ library is linked, apart from libsystemd to hear about lock and sleep. The inner loops are built three times and picked when it starts.
CXX      := g++
OPT      ?= -O3
BUILD    ?= build
CXXFLAGS := -std=c++20 $(OPT) -Wall -Wextra -fvisibility=hidden
LDFLAGS  := -pthread -Wl,-z,now -Wl,-z,relro -Wl,--as-needed
HEADERS  := $(wildcard engine/*.hpp) $(wildcard helper/*.hpp)
KERNELS  := $(BUILD)/k-plain.o $(BUILD)/k-avx2.o $(BUILD)/k-avx512.o

ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

$(BUILD)/k-plain.o: engine/kernels.cpp $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -DKERNEL_SET=Plain -c $< -o $@
$(BUILD)/k-avx2.o: engine/kernels.cpp $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -mavx2 -mfma -DKERNEL_SET=Avx2 -c $< -o $@
$(BUILD)/k-avx512.o: engine/kernels.cpp $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -mavx512f -mavx512vl -mavx512dq -mavx512bw -mfma -mprefer-vector-width=512 -DKERNEL_SET=Avx512 -c $< -o $@
$(BUILD)/%.o: engine/%.cpp $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -c $< -o $@
# Drawn hands take a lot of arithmetic, so that part is built for speed.
$(BUILD)/pretend.o: test/pretend.cpp test/pretend.hpp
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -ffast-math -c $< -o $@
$(BUILD)/%.o: test/%.cpp test/pretend.hpp $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -c $< -o $@
$(BUILD)/%.o: helper/%.cpp $(HEADERS)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -c $< -o $@
$(BUILD)/highfive: $(BUILD)/main.o $(BUILD)/camera.o $(BUILD)/desk.o $(BUILD)/gestures.o $(BUILD)/hands.o $(BUILD)/net.o $(KERNELS)
	$(CXX) $(OPT) -s $^ $(LDFLAGS) -lsystemd -o $@
$(BUILD)/play-clip: $(BUILD)/play-clip.o $(BUILD)/pretend.o $(BUILD)/paths.o
	$(CXX) $(OPT) $^ $(LDFLAGS) -o $@
$(BUILD)/camera-test: $(BUILD)/camera-test.o $(BUILD)/camera.o
	$(CXX) $(OPT) $^ $(LDFLAGS) -o $@
$(BUILD)/gestures-test: $(BUILD)/gestures-test.o $(BUILD)/gestures.o $(BUILD)/hands.o $(BUILD)/net.o $(BUILD)/pretend.o $(BUILD)/paths.o $(KERNELS)
	$(CXX) $(OPT) $^ $(LDFLAGS) -o $@
$(BUILD)/see-test: $(BUILD)/see-test.o $(BUILD)/gestures.o $(BUILD)/hands.o $(BUILD)/net.o $(BUILD)/pretend.o $(KERNELS)
	$(CXX) $(OPT) $^ $(LDFLAGS) -o $@

build: $(BUILD)/highfive

# The parts share nothing: make -j2 test runs them side by side. 
TOOLS := HIGHFIVE_TOOLS=$(abspath $(BUILD)) HIGHFIVE_MODELS=$(CURDIR)/models
test: test-asks test-gestures test-see test-camera test-helper test-bigbro
	@"$(CURDIR)/../tools/testguard" check
# An update starts every service a component lists. Only a person may start this one, so it is never listed.
test-asks:
	@"$(CURDIR)/../tools/testguard" check
	@if grep -q '"services' component.json; then echo "component.json lists the service: an update would turn the camera on"; exit 1; fi
test-gestures: $(BUILD)/gestures-test
	@"$(CURDIR)/../tools/testguard" check
	$< 150
	$< 150 1 15
test-see: $(BUILD)/see-test
	@"$(CURDIR)/../tools/testguard" check
	$(TOOLS) $<
test-camera: $(BUILD)/camera-test
	@"$(CURDIR)/../tools/testguard" check
	$<
test-helper: $(BUILD)/highfive $(BUILD)/play-clip
	@"$(CURDIR)/../tools/testguard" check
	$(TOOLS) python3 -B test/t_helper.py
test-bigbro: $(BUILD)/highfive $(BUILD)/play-clip
	@"$(CURDIR)/../tools/testguard" check
	$(TOOLS) python3 -B test/t_bigbro.py

$(BUILD)/run-net: test/run-net.cpp $(BUILD)/net.o $(KERNELS)
	$(CXX) $(CXXFLAGS) $^ $(LDFLAGS) -o $@

# Run in the release builder with an empty BUILD, then commit prebuilt/.
ready: build
	install -Dm755 $(BUILD)/highfive prebuilt/highfive
	sha256sum Makefile engine/* helper/* | sha256sum > prebuilt/source

clean:
	$(RM) -r $(BUILD)
.PHONY: build ready test test-asks test-gestures test-see test-camera test-helper test-bigbro clean
