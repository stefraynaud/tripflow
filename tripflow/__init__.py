# Copyright 2026 Stephane Raynaud
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""tripflow -- animated travel-map generator.

Reads one or more ordered lists of stops (address + optional label),
geocodes them, builds routes between the stops (following real roads via
OSRM, or a curved "flight" arc), and renders an animated video/gif of a
marker travelling along the active trip's route, with labels popping up at
labeled stops and any other configured trips shown as static, faded lines
in the background.

See `tripflow --help`, or `tripflow --init-config myconfig.ini` to get
a starter configuration file.
"""

# year.month.build; a release build takes it from its tag
__version__ = "2026.12.0"
