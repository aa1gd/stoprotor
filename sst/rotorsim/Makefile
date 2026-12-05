# Builds the `rotorsim` SST element library (design: docs/design/rotorsim.md).
# Inside the container:  make -C sst/rotorsim
# Load without registering:  sst --add-lib-path=sst/rotorsim/build <config.py>
BUILD_DIR := build
CXX      := $(shell sst-config --CXX)
CXXFLAGS := $(shell sst-config --ELEMENT_CXXFLAGS) -std=c++17 -O2 -Wall -Wextra -MMD -MP
LDFLAGS  := $(shell sst-config --ELEMENT_LDFLAGS)

SRCS := schedule.cc rotorSwitch.cc rack.cc policies.cc rotorlbCore.cc packetEngine.cc rlbInt.cc rlbMaster.cc rlbMasterComponent.cc stopCore.cc liveRoutes.cc
OBJS := $(SRCS:%.cc=$(BUILD_DIR)/%.o)
LIB  := $(BUILD_DIR)/librotorsim.so

all: $(LIB)

$(BUILD_DIR)/%.o: %.cc
	@mkdir -p $(BUILD_DIR)
	$(CXX) $(CXXFLAGS) -fPIC -c $< -o $@

$(LIB): $(OBJS)
	$(CXX) $(OBJS) -o $@ $(LDFLAGS)

clean:
	rm -rf $(BUILD_DIR)

-include $(OBJS:.o=.d)

.PHONY: all clean
