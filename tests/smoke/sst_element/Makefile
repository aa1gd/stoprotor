# Builds the `smoketest` SST element library against the SST-core found on PATH.
# Run inside the container:  make
# Load it without registering:  sst --add-lib-path=$(pwd)/build <config.py>
# (sst-register would edit a config file inside the throwaway container; --add-lib-path is stateless.)
BUILD_DIR := build
CXX      := $(shell sst-config --CXX)
CXXFLAGS := $(shell sst-config --ELEMENT_CXXFLAGS) -Wall -Wextra
LDFLAGS  := $(shell sst-config --ELEMENT_LDFLAGS)

LIB := $(BUILD_DIR)/libsmoketest.so
SRC := pinger.cc

all: $(LIB)

$(LIB): $(SRC) pinger.h
	@mkdir -p $(BUILD_DIR)
	$(CXX) $(CXXFLAGS) $(SRC) -o $@ $(LDFLAGS)

clean:
	rm -rf $(BUILD_DIR)

.PHONY: all clean
